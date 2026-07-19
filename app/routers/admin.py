from fastapi import APIRouter, Depends, Request, Form, status, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from sqlalchemy import asc
import json

from app.core.database import get_db
from app.auth.dependencies import get_current_user_from_token
from app.models.user import User, UserRole
from app.models.esm import (
    Service, RequestType, FormField, Workflow, 
    WorkflowStage, ApprovalRule, AssignmentRule, RolePermission
)

router = APIRouter(prefix="/admin", tags=["Service Catalog Management"])
templates = Jinja2Templates(directory="app/templates")

def check_admin_access(request: Request, db: Session):
    user = get_current_user_from_token(request, db)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="الرجاء تسجيل الدخول")
    if user.role != UserRole.ADMIN.value:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="غير مسموح لك بالدخول إلى لوحة التحكم")
    return user

@router.get("/", response_class=HTMLResponse)
def admin_dashboard(request: Request, db: Session = Depends(get_db)):
    user = check_admin_access(request, db)
    
    # Fetch all data for administration overview
    services = db.query(Service).all()
    request_types = db.query(RequestType).all()
    workflows = db.query(Workflow).all()
    assignment_rules = db.query(AssignmentRule).all()
    users = db.query(User).all()
    
    return templates.TemplateResponse(
        request,
        "admin_dashboard.html",
        {
            "current_user": user,
            "services": services,
            "request_types": request_types,
            "workflows": workflows,
            "assignment_rules": assignment_rules,
            "users": users,
            "active_tab": "services"
        }
    )

# --- Service Catalog Routes ---
@router.post("/services/create")
def create_service(
    request: Request,
    name: str = Form(...),
    description: str = Form(None),
    icon: str = Form("bi-gear"),
    db: Session = Depends(get_db)
):
    check_admin_access(request, db)
    service = Service(name=name, description=description, icon=icon, is_active=True)
    db.add(service)
    db.commit()
    return RedirectResponse(url="/admin", status_code=status.HTTP_303_SEE_OTHER)

@router.post("/services/{service_id}/edit")
def edit_service(
    request: Request,
    service_id: int,
    name: str = Form(...),
    description: str = Form(None),
    icon: str = Form("bi-gear"),
    is_active: bool = Form(True),
    db: Session = Depends(get_db)
):
    check_admin_access(request, db)
    service = db.query(Service).filter(Service.id == service_id).first()
    if service:
        service.name = name
        service.description = description
        service.icon = icon
        service.is_active = is_active
        db.commit()
    return RedirectResponse(url="/admin", status_code=status.HTTP_303_SEE_OTHER)

@router.post("/services/{service_id}/delete")
def delete_service(request: Request, service_id: int, db: Session = Depends(get_db)):
    check_admin_access(request, db)
    service = db.query(Service).filter(Service.id == service_id).first()
    if service:
        db.delete(service)
        db.commit()
    return RedirectResponse(url="/admin", status_code=status.HTTP_303_SEE_OTHER)

# --- Request Type Routes ---
@router.post("/request-types/create")
def create_request_type(
    request: Request,
    service_id: int = Form(...),
    name: str = Form(...),
    description: str = Form(None),
    workflow_id: int = Form(None),
    approval_required: bool = Form(False),
    approval_levels: int = Form(1),
    db: Session = Depends(get_db)
):
    check_admin_access(request, db)
    rt = RequestType(
        service_id=service_id,
        name=name,
        description=description,
        workflow_id=workflow_id,
        approval_required=approval_required,
        approval_levels=approval_levels,
        is_active=True
    )
    db.add(rt)
    db.commit()
    return RedirectResponse(url=f"/admin?tab=request_types", status_code=status.HTTP_303_SEE_OTHER)

@router.post("/request-types/{rt_id}/edit")
def edit_request_type(
    request: Request,
    rt_id: int,
    service_id: int = Form(...),
    name: str = Form(...),
    description: str = Form(None),
    workflow_id: int = Form(None),
    approval_required: bool = Form(False),
    approval_levels: int = Form(1),
    is_active: bool = Form(True),
    db: Session = Depends(get_db)
):
    check_admin_access(request, db)
    rt = db.query(RequestType).filter(RequestType.id == rt_id).first()
    if rt:
        rt.service_id = service_id
        rt.name = name
        rt.description = description
        rt.workflow_id = workflow_id
        rt.approval_required = approval_required
        rt.approval_levels = approval_levels
        rt.is_active = is_active
        db.commit()
    return RedirectResponse(url="/admin?tab=request_types", status_code=status.HTTP_303_SEE_OTHER)

@router.post("/request-types/{rt_id}/delete")
def delete_request_type(request: Request, rt_id: int, db: Session = Depends(get_db)):
    check_admin_access(request, db)
    rt = db.query(RequestType).filter(RequestType.id == rt_id).first()
    if rt:
        db.delete(rt)
        db.commit()
    return RedirectResponse(url="/admin?tab=request_types", status_code=status.HTTP_303_SEE_OTHER)

# --- Dynamic Form Builder Routes ---
@router.get("/request-types/{rt_id}/fields", response_class=HTMLResponse)
def view_request_type_fields(request: Request, rt_id: int, db: Session = Depends(get_db)):
    user = check_admin_access(request, db)
    rt = db.query(RequestType).filter(RequestType.id == rt_id).first()
    if not rt:
        raise HTTPException(status_code=404, detail="نوع الطلب غير موجود")
        
    fields = db.query(FormField).filter(FormField.request_type_id == rt_id).order_by(FormField.field_order.asc()).all()
    return templates.TemplateResponse(
        request,
        "admin_form_builder.html",
        {
            "current_user": user,
            "request_type": rt,
            "fields": fields
        }
    )

@router.post("/request-types/{rt_id}/fields/add")
def add_form_field(
    request: Request,
    rt_id: int,
    name: str = Form(...),
    label: str = Form(...),
    field_type: str = Form(...),
    is_required: bool = Form(False),
    default_value: str = Form(None),
    options: str = Form(None),
    placeholder: str = Form(None),
    help_text: str = Form(None),
    field_order: int = Form(0),
    db: Session = Depends(get_db)
):
    check_admin_access(request, db)
    field = FormField(
        request_type_id=rt_id,
        name=name.strip().lower().replace(" ", "_"),
        label=label,
        field_type=field_type,
        is_required=is_required,
        default_value=default_value,
        options=options,
        placeholder=placeholder,
        help_text=help_text,
        field_order=field_order
    )
    db.add(field)
    db.commit()
    return RedirectResponse(url=f"/admin/request-types/{rt_id}/fields", status_code=status.HTTP_303_SEE_OTHER)

@router.post("/fields/{field_id}/delete")
def delete_form_field(request: Request, field_id: int, db: Session = Depends(get_db)):
    check_admin_access(request, db)
    field = db.query(FormField).filter(FormField.id == field_id).first()
    if field:
        rt_id = field.request_type_id
        db.delete(field)
        db.commit()
        return RedirectResponse(url=f"/admin/request-types/{rt_id}/fields", status_code=status.HTTP_303_SEE_OTHER)
    return RedirectResponse(url="/admin", status_code=status.HTTP_303_SEE_OTHER)

# --- Workflow Engine Routes ---
@router.post("/workflows/create")
def create_workflow(request: Request, name: str = Form(...), description: str = Form(None), db: Session = Depends(get_db)):
    check_admin_access(request, db)
    wf = Workflow(name=name, description=description)
    db.add(wf)
    db.commit()
    return RedirectResponse(url="/admin?tab=workflows", status_code=status.HTTP_303_SEE_OTHER)

@router.post("/workflows/{wf_id}/stages/add")
def add_workflow_stage(
    request: Request,
    wf_id: int,
    name: str = Form(...),
    status_value: str = Form(...),
    stage_order: int = Form(0),
    db: Session = Depends(get_db)
):
    check_admin_access(request, db)
    stage = WorkflowStage(
        workflow_id=wf_id,
        name=name,
        status_value=status_value,
        stage_order=stage_order
    )
    db.add(stage)
    db.commit()
    return RedirectResponse(url="/admin?tab=workflows", status_code=status.HTTP_303_SEE_OTHER)

# --- Assignment Engine Routes ---
@router.post("/assignments/create")
def create_assignment_rule(
    request: Request,
    service_id: int = Form(None),
    request_type_id: int = Form(None),
    department: str = Form(None),
    priority: str = Form(None),
    assigned_to_id: int = Form(...),
    db: Session = Depends(get_db)
):
    check_admin_access(request, db)
    rule = AssignmentRule(
        service_id=service_id if service_id and service_id > 0 else None,
        request_type_id=request_type_id if request_type_id and request_type_id > 0 else None,
        department=department if department and department != "all" else None,
        priority=priority if priority and priority != "all" else None,
        assigned_to_id=assigned_to_id
    )
    db.add(rule)
    db.commit()
    return RedirectResponse(url="/admin?tab=assignments", status_code=status.HTTP_303_SEE_OTHER)

@router.post("/assignments/{rule_id}/delete")
def delete_assignment_rule(request: Request, rule_id: int, db: Session = Depends(get_db)):
    check_admin_access(request, db)
    rule = db.query(AssignmentRule).filter(AssignmentRule.id == rule_id).first()
    if rule:
        db.delete(rule)
        db.commit()
    return RedirectResponse(url="/admin?tab=assignments", status_code=status.HTTP_303_SEE_OTHER)
