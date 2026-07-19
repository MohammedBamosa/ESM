from fastapi import APIRouter, Depends, Request, Form, UploadFile, File, status, HTTPException, BackgroundTasks
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from typing import List, Optional
import os
import json
import tempfile
import shutil

from app.core.database import get_db, SessionLocal
from app.auth.dependencies import get_current_user_from_token
from app.services.ticket_service import TicketService
from app.services.notification_service import NotificationService
from app.models.ticket import TicketStatus, TicketType, TicketPriority, Ticket
from app.models.user import User, UserRole
from app.models.esm import Service, RequestType, FormField, WorkflowStage
from app.utils.file_upload import secure_filename, save_uploaded_file_background, verify_file_signature, MAX_FILE_SIZE

templates = Jinja2Templates(directory="app/templates")

router = APIRouter(prefix="/tickets", tags=["Tickets"])

@router.get("/create", response_class=HTMLResponse)
def create_ticket_page(request: Request, db: Session = Depends(get_db)):
    """
    عرض صفحة إنشاء تذكرة جديدة.
    يتم جلب أقسام الخدمات والطلبات الديناميكية المتاحة من قاعدة البيانات بدلاً من القيم الثابتة.
    """
    user = get_current_user_from_token(request, db)
    if not user:
        return RedirectResponse(url="/auth/login", status_code=status.HTTP_303_SEE_OTHER)
        
    services = db.query(Service).filter(Service.is_active == True).all()
    return templates.TemplateResponse(
        request,
        "create_ticket.html",
        {
            "current_user": user,
            "services": services,
            "ticket_types": [t.value for t in TicketType],
            "priorities": [p.value for p in TicketPriority],
            "error": None
        }
    )

@router.get("/api/request-types/{service_id}")
def get_service_request_types(service_id: int, request: Request, db: Session = Depends(get_db)):
    """
    مستدعى عبر AJAX للحصول على قائمة الطلبات المرتبطة بالخدمة المحددة ديناميكياً
    """
    user = get_current_user_from_token(request, db)
    if not user:
        return JSONResponse(status_code=401, content={"detail": "غير مصرح"})
        
    request_types = db.query(RequestType).filter(
        RequestType.service_id == service_id,
        RequestType.is_active == True
    ).all()
    
    return [
        {
            "id": rt.id,
            "name": rt.name,
            "description": rt.description,
            "approval_required": rt.approval_required
        }
        for rt in request_types
    ]

@router.get("/api/fields/{rt_id}")
def get_request_type_fields(rt_id: int, request: Request, db: Session = Depends(get_db)):
    """
    مستدعى عبر AJAX للحصول على حقول النموذج المخصصة لنوع الطلب المختار لبناء الواجهة ديناميكياً
    """
    user = get_current_user_from_token(request, db)
    if not user:
        return JSONResponse(status_code=401, content={"detail": "غير مصرح"})
        
    fields = db.query(FormField).filter(FormField.request_type_id == rt_id).order_by(FormField.field_order.asc()).all()
    
    return [
        {
            "id": f.id,
            "name": f.name,
            "label": f.label,
            "field_type": f.field_type,
            "is_required": f.is_required,
            "default_value": f.default_value,
            "options": [opt.strip() for opt in f.options.split(",")] if f.options else [],
            "placeholder": f.placeholder,
            "help_text": f.help_text
        }
        for f in fields
    ]

@router.post("/create")
async def create_ticket(
    request: Request,
    background_tasks: BackgroundTasks,
    title: str = Form(...),
    description: str = Form(...),
    priority: str = Form(...),
    service_id: Optional[int] = Form(None),
    request_type_id: Optional[int] = Form(None),
    attachments: List[UploadFile] = File([]),
    db: Session = Depends(get_db)
):
    """
    معالجة نموذج إنشاء تذكرة جديدة مع حفظ البيانات الديناميكية والحقول المخصصة ومزامنة المرفقات غير المحظورة
    """
    user = get_current_user_from_token(request, db)
    if not user:
        return RedirectResponse(url="/auth/login", status_code=status.HTTP_303_SEE_OTHER)
        
    # التحقق من البيانات الأساسية
    if not title.strip() or not description.strip():
        services = db.query(Service).filter(Service.is_active == True).all()
        return templates.TemplateResponse(
            request,
            "create_ticket.html",
            {
                "current_user": user,
                "services": services,
                "priorities": [p.value for p in TicketPriority],
                "error": "جميع الحقول الأساسية مطلوبة"
            }
        )
        
    # قراءة البيانات الديناميكية المخصصة للـ Form Builder
    custom_fields_data = {}
    if request_type_id:
        form_data = await request.form()
        fields = db.query(FormField).filter(FormField.request_type_id == request_type_id).all()
        for field in fields:
            # استخراج قيمة الحقل من طلب الفورم
            val = form_data.get(field.name)
            if field.is_required and not val:
                services = db.query(Service).filter(Service.is_active == True).all()
                return templates.TemplateResponse(
                    request,
                    "create_ticket.html",
                    {
                        "current_user": user,
                        "services": services,
                        "priorities": [p.value for p in TicketPriority],
                        "error": f"الحقل المخصص '{field.label}' مطلوب"
                    }
                )
            custom_fields_data[field.label] = val if val else field.default_value

    # تحديد الاسم لنوع الطلب للتوافقية
    ticket_type = "طلب خدمة عام"
    if request_type_id:
        rt_obj = db.query(RequestType).filter(RequestType.id == request_type_id).first()
        if rt_obj:
            ticket_type = rt_obj.name

    # إنشاء التذكرة في قاعدة البيانات
    ticket = TicketService.create_ticket(
        db=db,
        user_id=user.id,
        title=title,
        description=description,
        ticket_type=ticket_type,
        priority=priority,
        service_id=service_id,
        request_type_id=request_type_id,
        custom_fields_data=custom_fields_data
    )
    
    # معالجة وحفظ المرفقات في الخلفية بشكل غير حاصر (Asynchronous)
    for attachment in attachments:
        if attachment.filename:
            # التحقق الفوري الأولي من الحجم لتفادي إرهاق المعالج في الخلفية
            content = await attachment.read()
            if len(content) > MAX_FILE_SIZE:
                continue
                
            # حفظ الملف في ملف مؤقت لتمريره لخلفية العمل بأمان
            temp_file = tempfile.NamedTemporaryFile(delete=False)
            temp_file.write(content)
            temp_file.close()
            
            # تهيئة المسارات المحددة للتذكرة
            from app.core.config import settings
            ticket_dir = os.path.join(settings.UPLOAD_DIR, str(ticket.id))
            safe_name = secure_filename(attachment.filename)
            
            # إطلاق المهمة في الخلفية
            background_tasks.add_task(
                save_uploaded_file_background,
                temp_file.name,
                ticket_dir,
                safe_name,
                ticket.id,
                SessionLocal
            )
                
    return RedirectResponse(url=f"/tickets/{ticket.id}", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/approvals", response_class=HTMLResponse)
def approvals_page(request: Request, db: Session = Depends(get_db)):
    """
    صفحة طلبات الاعتماد والموافقات للمسؤولين والمدراء
    """
    user = get_current_user_from_token(request, db)
    if not user:
        return RedirectResponse(url="/auth/login", status_code=status.HTTP_303_SEE_OTHER)
        
    if user.role != UserRole.MANAGER.value and user.role != UserRole.ADMIN.value:
        raise HTTPException(status_code=403, detail="هذه الصفحة للمدراء ومسؤولي النظام فقط")
        
    # جلب الطلبات قيد الموافقة بناءً على المسؤول
    if user.role == UserRole.ADMIN.value:
        tickets = db.query(Ticket).filter(
            Ticket.status == TicketStatus.PENDING_APPROVAL.value
        ).order_by(Ticket.created_at.desc()).all()
    else:
        tickets = db.query(Ticket).join(User, Ticket.user_id == User.id).filter(
            Ticket.status == TicketStatus.PENDING_APPROVAL.value,
            User.department == user.department
        ).order_by(Ticket.created_at.desc()).all()
    
    return templates.TemplateResponse(
        request,
        "approvals.html",
        {
            "current_user": user,
            "tickets": tickets
        }
    )


def check_ticket_access(user: User, ticket: Ticket) -> bool:
    """
    التحقق من صلاحيات العرض للتذكرة
    """
    if user.role == UserRole.ADMIN.value:
        return True
    if user.id == ticket.user_id:
        return True
    if ticket.assigned_to_id and user.id == ticket.assigned_to_id:
        return True
    if user.role == UserRole.IT_SUPPORT.value and ticket.status != TicketStatus.PENDING_APPROVAL.value:
        return True
    if ticket.creator and (ticket.creator.manager_id == user.id or ticket.creator.department == user.department):
        return True
    return False


@router.get("/{ticket_id}", response_class=HTMLResponse)
def ticket_detail_page(ticket_id: int, request: Request, db: Session = Depends(get_db)):
    """
    صفحة تفاصيل التذكرة وعرض البيانات الديناميكية
    """
    user = get_current_user_from_token(request, db)
    if not user:
        return RedirectResponse(url="/auth/login", status_code=status.HTTP_303_SEE_OTHER)
        
    ticket = TicketService.get_ticket_by_id(db, ticket_id)
    if not ticket:
        raise HTTPException(status_code=404, detail="التذكرة غير موجودة")
        
    if not check_ticket_access(user, ticket):
        raise HTTPException(status_code=403, detail="ليس لديك صلاحية لعرض هذه التذكرة")
        
    # جلب جميع الفنيين المتاحين للتعيين
    technicians = db.query(User).filter(User.role.in_([UserRole.IT_SUPPORT.value, UserRole.ADMIN.value])).all()
    
    # فك الحقول المخصصة وعرضها بصيغة معبرة
    custom_fields = {}
    if ticket.custom_fields_data:
        try:
            custom_fields = json.loads(ticket.custom_fields_data)
        except Exception:
            custom_fields = {}

    # مراحل سير العمل التابعة للطلب
    stages = []
    if ticket.request_type and ticket.request_type.workflow:
        stages = ticket.request_type.workflow.stages

    return templates.TemplateResponse(
        request,
        "ticket_detail.html",
        {
            "current_user": user,
            "ticket": ticket,
            "ticket_statuses": [s.value for s in TicketStatus if s != TicketStatus.PENDING_APPROVAL],
            "technicians": technicians,
            "custom_fields": custom_fields,
            "stages": stages,
            "error": None
        }
    )

@router.post("/{ticket_id}/assign")
def assign_technician(
    ticket_id: int,
    request: Request,
    technician_id: int = Form(...),
    db: Session = Depends(get_db)
):
    """
    تعيين الفني التابع للخدمة للبدء في حل التذكرة
    """
    user = get_current_user_from_token(request, db)
    if not user or user.role not in [UserRole.IT_SUPPORT.value, UserRole.ADMIN.value]:
        raise HTTPException(status_code=403, detail="هذه العملية للدعم الفني والآدمن فقط")
        
    ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="التذكرة غير موجودة")
        
    if technician_id == 0:
        ticket.assigned_to_id = None
    else:
        ticket.assigned_to_id = technician_id
        # تحويل حالة التذكرة لـ 'تم التعيين' أو 'قيد التنفيذ' تلقائياً
        ticket.status = TicketStatus.IN_PROGRESS.value
        if ticket.request_type_id:
            rt = db.query(RequestType).filter(RequestType.id == ticket.request_type_id).first()
            if rt and rt.workflow_id:
                stage = db.query(WorkflowStage).filter(
                    WorkflowStage.workflow_id == rt.workflow_id,
                    WorkflowStage.status_value == "Assigned"
                ).first()
                if stage:
                    ticket.current_stage_id = stage.id
        
    db.commit()
    db.refresh(ticket)
    NotificationService.notify_ticket_assigned(db, ticket)
    return RedirectResponse(url=f"/tickets/{ticket_id}", status_code=status.HTTP_303_SEE_OTHER)

@router.post("/{ticket_id}/comments")
def add_comment(
    ticket_id: int,
    request: Request,
    content: str = Form(...),
    db: Session = Depends(get_db)
):
    """
    إضافة تعليق جديد إلى الطلب
    """
    user = get_current_user_from_token(request, db)
    if not user:
        return RedirectResponse(url="/auth/login", status_code=status.HTTP_303_SEE_OTHER)
        
    ticket = TicketService.get_ticket_by_id(db, ticket_id)
    if not ticket:
        raise HTTPException(status_code=404, detail="التذكرة غير موجودة")
        
    if not check_ticket_access(user, ticket):
        raise HTTPException(status_code=403, detail="ليس لديك صلاحية لإضافة تعليق")
        
    if content.strip():
        TicketService.add_comment(db, ticket_id, user.id, content)
        
    return RedirectResponse(url=f"/tickets/{ticket_id}", status_code=status.HTTP_303_SEE_OTHER)

@router.post("/{ticket_id}/attachments")
async def add_attachment(
    ticket_id: int,
    request: Request,
    background_tasks: BackgroundTasks,
    attachment: UploadFile = File(...),
    db: Session = Depends(get_db)
):
    """
    تحميل ملف مرفق من داخل التذكرة بشكل غير حاصر بالخلفية
    """
    user = get_current_user_from_token(request, db)
    if not user:
        return RedirectResponse(url="/auth/login", status_code=status.HTTP_303_SEE_OTHER)
        
    ticket = TicketService.get_ticket_by_id(db, ticket_id)
    if not ticket:
        raise HTTPException(status_code=404, detail="التذكرة غير موجودة")
        
    if not check_ticket_access(user, ticket):
        raise HTTPException(status_code=403, detail="ليس لديك صلاحية للمرفقات")
        
    if attachment.filename:
        content = await attachment.read()
        if len(content) <= MAX_FILE_SIZE:
            temp_file = tempfile.NamedTemporaryFile(delete=False)
            temp_file.write(content)
            temp_file.close()
            
            from app.core.config import settings
            ticket_dir = os.path.join(settings.UPLOAD_DIR, str(ticket_id))
            safe_name = secure_filename(attachment.filename)
            
            background_tasks.add_task(
                save_uploaded_file_background,
                temp_file.name,
                ticket_dir,
                safe_name,
                ticket_id,
                SessionLocal
            )
        
    return RedirectResponse(url=f"/tickets/{ticket_id}", status_code=status.HTTP_303_SEE_OTHER)

@router.post("/{ticket_id}/approve")
def approve_ticket(ticket_id: int, request: Request, db: Session = Depends(get_db)):
    """
    اعتماد وموافقة المسؤول على الطلب
    """
    user = get_current_user_from_token(request, db)
    if not user:
        return RedirectResponse(url="/auth/login", status_code=status.HTTP_303_SEE_OTHER)
        
    ticket = TicketService.get_ticket_by_id(db, ticket_id)
    if not ticket:
        raise HTTPException(status_code=404, detail="التذكرة غير موجودة")
        
    if user.role != UserRole.ADMIN.value:
        if not (ticket.creator and (ticket.creator.manager_id == user.id or ticket.creator.department == user.department)):
            raise HTTPException(status_code=403, detail="هذه العملية لمدير الموظف أو مسؤول القسم فقط")
        
    TicketService.approve_ticket(db, ticket_id, user.id)
    return RedirectResponse(url=f"/tickets/{ticket_id}", status_code=status.HTTP_303_SEE_OTHER)

@router.post("/{ticket_id}/reject")
def reject_ticket(ticket_id: int, request: Request, db: Session = Depends(get_db)):
    """
    رفض المسؤول للطلب وإغلاقه
    """
    user = get_current_user_from_token(request, db)
    if not user:
        return RedirectResponse(url="/auth/login", status_code=status.HTTP_303_SEE_OTHER)
        
    ticket = TicketService.get_ticket_by_id(db, ticket_id)
    if not ticket:
        raise HTTPException(status_code=404, detail="التذكرة غير موجودة")
        
    if user.role != UserRole.ADMIN.value:
        if not (ticket.creator and (ticket.creator.manager_id == user.id or ticket.creator.department == user.department)):
            raise HTTPException(status_code=403, detail="هذه العملية لمدير الموظف أو مسؤول القسم فقط")
        
    TicketService.reject_ticket(db, ticket_id, user.id)
    return RedirectResponse(url=f"/tickets/{ticket_id}", status_code=status.HTTP_303_SEE_OTHER)

@router.post("/{ticket_id}/status")
def update_status(
    ticket_id: int,
    request: Request,
    status_val: str = Form(...),
    stage_id: Optional[int] = Form(None),
    db: Session = Depends(get_db)
):
    """
    تحديث حالة التذكرة ومرحلة سير العمل يدوياً من قبل فني الدعم
    """
    user = get_current_user_from_token(request, db)
    if not user or user.role not in [UserRole.IT_SUPPORT.value, UserRole.ADMIN.value]:
        raise HTTPException(status_code=403, detail="هذه العملية للدعم الفني والآدمن فقط")
        
    TicketService.update_ticket_status(db, ticket_id, status_val, stage_id)
    return RedirectResponse(url=f"/tickets/{ticket_id}", status_code=status.HTTP_303_SEE_OTHER)
