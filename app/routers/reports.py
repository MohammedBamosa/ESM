import io
from datetime import datetime, timedelta, date
from typing import Optional, List
from fastapi import APIRouter, Depends, Request, status, HTTPException, Query
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, and_, or_, desc
from sqlalchemy.orm import Session

import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

from app.core.database import get_db
from app.auth.dependencies import get_current_user_from_token
from app.models.user import User, UserRole
from app.models.ticket import Ticket, TicketStatus, TicketPriority, TicketType

router = APIRouter(prefix="/reports", tags=["Reports"])
templates = Jinja2Templates(directory="app/templates")

def get_reports_authorized_user(request: Request, db: Session):
    """
    التحقق من أن المستخدم مسجل دخول وصلاحيته Admin أو Manager فقط.
    """
    user = get_current_user_from_token(request, db)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="الرجاء تسجيل الدخول")
    if user.role not in [UserRole.ADMIN.value, UserRole.MANAGER.value]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="غير مصرح لك بالوصول لصفحة التقارير")
    return user

def build_filtered_ticket_query(
    db: Session,
    user: User,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    department: Optional[str] = None,
    category: Optional[str] = None,
    status_val: Optional[str] = None,
    priority: Optional[str] = None,
    assigned_to_id: Optional[int] = None,
    manager_id: Optional[int] = None,
    user_id: Optional[int] = None,
    overdue_only: bool = False
):
    """
    بناء استعلام تصفية التذاكر بناءً على الفلاتر وصلاحيات المستخدم الحالي.
    """
    query = db.query(Ticket).join(User, Ticket.user_id == User.id)
    
    # حماية صلاحيات المدير المباشر: يرى فقط تذاكر موظفي قسمه
    if user.role == UserRole.MANAGER.value:
        query = query.filter(User.department == user.department)
        
    # تصفية بالتاريخ
    if date_from:
        try:
            df = datetime.strptime(date_from, "%Y-%m-%d")
            query = query.filter(Ticket.created_at >= df)
        except ValueError:
            pass
    if date_to:
        try:
            dt = datetime.strptime(date_to, "%Y-%m-%d") + timedelta(days=1)
            query = query.filter(Ticket.created_at < dt)
        except ValueError:
            pass
            
    # تصفية بالقسم
    if department and department != "all":
        # لو المدير اختار قسم غير قسمه، الاستعلام الأساسي يمنعه لكن للتأكيد نطبق التصفية
        if user.role == UserRole.ADMIN.value:
            query = query.filter(User.department == department)
        else:
            query = query.filter(User.department == user.department)
            
    # تصفية بنوع الطلب (Category)
    if category and category != "all":
        query = query.filter(Ticket.ticket_type == category)
        
    # تصفية بالحالة
    if status_val and status_val != "all":
        query = query.filter(Ticket.status == status_val)
        
    # تصفية بالأولوية
    if priority and priority != "all":
        query = query.filter(Ticket.priority == priority)
        
    # تصفية بالمهندس المعين
    if assigned_to_id and assigned_to_id != 0:
        query = query.filter(Ticket.assigned_to_id == assigned_to_id)
        
    # تصفية بالمدير المباشر لمقدم الطلب
    if manager_id and manager_id != 0:
        query = query.filter(User.manager_id == manager_id)
        
    # تصفية بالموظف مقدم الطلب
    if user_id and user_id != 0:
        query = query.filter(Ticket.user_id == user_id)

    # التذاكر المتأخرة فقط (غير مغلقة أو مكتملة ومر عليها أكثر من 3 أيام)
    if overdue_only:
        three_days_ago = datetime.utcnow() - timedelta(days=3)
        query = query.filter(
            Ticket.status.notin_([TicketStatus.COMPLETED.value, TicketStatus.CLOSED.value]),
            Ticket.created_at < three_days_ago
        )
        
    return query

@router.get("/dashboard", response_class=HTMLResponse)
def reports_dashboard(
    request: Request,
    report_type: str = "tickets", # reports: tickets, users, departments, performance
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    department: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    status_val: Optional[str] = Query(None),
    priority: Optional[str] = Query(None),
    assigned_to_id: Optional[int] = Query(None),
    manager_id: Optional[int] = Query(None),
    user_id: Optional[int] = Query(None),
    page: int = 1,
    limit: int = 15,
    db: Session = Depends(get_db)
):
    user = get_reports_authorized_user(request, db)
    
    # جلب قوائم الفلاتر المساعدة
    departments_list = ["المالية", "الموارد البشرية", "المبيعات", "المشتريات", "تقنية المعلومات", "الإدارة العامة"]
    from app.models.esm import RequestType
    categories_list = [rt.name for rt in db.query(RequestType).filter(RequestType.is_active == True).all()]
    if not categories_list:
        categories_list = [t.value for t in TicketType]
    statuses_list = [s.value for s in TicketStatus]
    priorities_list = [p.value for p in TicketPriority]
    
    # قائمة الفنيين (الدعم والآدمن)
    technicians = db.query(User).filter(User.role.in_([UserRole.IT_SUPPORT.value, UserRole.ADMIN.value])).all()
    # قائمة المدراء
    managers_list = db.query(User).filter(User.role == UserRole.MANAGER.value).all()
    # قائمة الموظفين
    if user.role == UserRole.ADMIN.value:
        employees = db.query(User).all()
    else:
        employees = db.query(User).filter(User.department == user.department).all()

    # استدعاء الاستعلام الأساسي للتذاكر المفلترة
    tickets_query = build_filtered_ticket_query(
        db, user, date_from, date_to, department, category, status_val, priority, assigned_to_id, manager_id, user_id
    )
    
    # حساب الإحصائيات لتقرير الأداء والأقسام
    total_filtered_tickets = tickets_query.count()
    
    # الترقيم (Pagination)
    offset = (page - 1) * limit
    paginated_tickets = tickets_query.order_by(Ticket.created_at.desc()).offset(offset).limit(limit).all()
    total_pages = (total_filtered_tickets + limit - 1) // limit if total_filtered_tickets > 0 else 1

    # بيانات تقرير المستخدمين
    users_query = db.query(User)
    if user.role == UserRole.MANAGER.value:
        users_query = users_query.filter(User.department == user.department)
    
    total_users = users_query.count()
    active_users = users_query.filter(User.is_active == True).count()
    inactive_users = users_query.filter(User.is_active == False).count()
    users_list = users_query.order_by(User.full_name).all()

    # بيانات تقرير الأقسام المجمع
    dept_stats = []
    depts_to_process = [user.department] if user.role == UserRole.MANAGER.value else departments_list
    for d in depts_to_process:
        d_tickets = db.query(Ticket).join(User, Ticket.user_id == User.id).filter(User.department == d)
        dept_stats.append({
            "name": d,
            "total": d_tickets.count(),
            "new": d_tickets.filter(Ticket.status == TicketStatus.NEW.value).count(),
            "pending": d_tickets.filter(Ticket.status == TicketStatus.PENDING_APPROVAL.value).count(),
            "in_progress": d_tickets.filter(Ticket.status == TicketStatus.IN_PROGRESS.value).count(),
            "completed": d_tickets.filter(Ticket.status == TicketStatus.COMPLETED.value).count(),
            "closed": d_tickets.filter(Ticket.status == TicketStatus.CLOSED.value).count(),
            "rejected": d_tickets.filter(Ticket.status == TicketStatus.REJECTED.value).count(),
        })

    # إحصائيات الأداء المتنوعة
    # 1. التذاكر المكتملة والمغلقة لحساب متوسط وقت الحل
    all_filtered = tickets_query.all()
    completed_tickets_list = [t for t in all_filtered if t.status in [TicketStatus.COMPLETED.value, TicketStatus.CLOSED.value]]
    avg_resolution_str = "N/A"
    if completed_tickets_list:
        total_seconds = sum([(t.updated_at - t.created_at).total_seconds() for t in completed_tickets_list])
        avg_hours = (total_seconds / len(completed_tickets_list)) / 3600
        avg_resolution_str = f"{avg_hours:.1f} ساعة"

    # 2. متوسط وقت اعتماد المدير
    approved_tickets_list = [t for t in all_filtered if t.requires_approval and t.status != TicketStatus.PENDING_APPROVAL.value]
    avg_approval_str = "N/A"
    if approved_tickets_list:
        total_sec = sum([(t.updated_at - t.created_at).total_seconds() for t in approved_tickets_list])
        avg_app_hours = (total_sec / len(approved_tickets_list)) / 3600
        avg_approval_str = f"{avg_app_hours:.1f} ساعة"

    # 3. الفنيون الأكثر إنجازاً للتذاكر
    tech_workload_list = []
    for tech in technicians:
        assigned_count = db.query(Ticket).filter(Ticket.assigned_to_id == tech.id).count()
        completed_count = db.query(Ticket).filter(Ticket.assigned_to_id == tech.id, Ticket.status.in_([TicketStatus.COMPLETED.value, TicketStatus.CLOSED.value])).count()
        tech_workload_list.append({
            "name": tech.full_name,
            "role": tech.role,
            "assigned": assigned_count,
            "completed": completed_count,
            "active": assigned_count - completed_count
        })

    # 4. الموظفين الأكثر فتحاً للتذاكر
    top_creators = []
    top_creators_query = db.query(User.full_name, func.count(Ticket.id).label("cnt"))\
        .join(Ticket, Ticket.user_id == User.id)
    if user.role == UserRole.MANAGER.value:
        top_creators_query = top_creators_query.filter(User.department == user.department)
    top_creators_data = top_creators_query.group_by(User.id).order_by(desc("cnt")).limit(5).all()
    for tc in top_creators_data:
        top_creators.append({"name": tc[0], "count": tc[1]})

    # 5. تصنيفات التذاكر الأكثر طلباً
    top_categories = []
    top_cat_query = db.query(Ticket.ticket_type, func.count(Ticket.id).label("cnt"))\
        .join(User, Ticket.user_id == User.id)
    if user.role == UserRole.MANAGER.value:
        top_cat_query = top_cat_query.filter(User.department == user.department)
    top_cat_data = top_cat_query.group_by(Ticket.ticket_type).order_by(desc("cnt")).limit(5).all()
    for tc in top_cat_data:
        top_categories.append({"name": tc[0], "count": tc[1]})

    # بيانات الرسوم البيانية (Charts)
    # أ. التذاكر حسب الحالة
    chart_status_labels = []
    chart_status_data = []
    for s in TicketStatus:
        lbl = s.value
        cnt = sum([1 for t in all_filtered if t.status == lbl])
        chart_status_labels.append(lbl)
        chart_status_data.append(cnt)

    # ب. التذاكر حسب الأولوية
    chart_priority_labels = []
    chart_priority_data = []
    for p in TicketPriority:
        lbl = p.value
        cnt = sum([1 for t in all_filtered if t.priority == lbl])
        chart_priority_labels.append(lbl)
        chart_priority_data.append(cnt)

    # ج. التذاكر حسب الأقسام
    chart_dept_labels = []
    chart_dept_data = []
    for ds in dept_stats:
        chart_dept_labels.append(ds["name"])
        chart_dept_data.append(ds["total"])

    # د. التذاكر اليومية خلال آخر 15 يوم
    chart_daily_labels = []
    chart_daily_data = []
    today = date.today()
    for i in range(14, -1, -1):
        day_d = today - timedelta(days=i)
        lbl = day_d.strftime("%Y-%m-%d")
        cnt = sum([1 for t in all_filtered if t.created_at.date() == day_d])
        chart_daily_labels.append(lbl)
        chart_daily_data.append(cnt)

    # هـ. التذاكر الشهرية خلال آخر 6 شهور
    chart_monthly_labels = []
    chart_monthly_data = []
    for i in range(5, -1, -1):
        month_start = (datetime.now() - timedelta(days=30*i)).replace(day=1)
        lbl = month_start.strftime("%Y-%m")
        cnt = sum([1 for t in all_filtered if t.created_at.strftime("%Y-%m") == lbl])
        chart_monthly_labels.append(lbl)
        chart_monthly_data.append(cnt)

    return templates.TemplateResponse(
        request,
        "reports_dashboard.html",
        {
            "current_user": user,
            "report_type": report_type,
            "date_from": date_from or "",
            "date_to": date_to or "",
            "selected_department": department or "all",
            "selected_category": category or "all",
            "selected_status": status_val or "all",
            "selected_priority": priority or "all",
            "selected_assigned_to": assigned_to_id or 0,
            "selected_manager_id": manager_id or 0,
            "selected_user_id": user_id or 0,
            "departments": departments_list,
            "categories": categories_list,
            "statuses": statuses_list,
            "priorities": priorities_list,
            "technicians": technicians,
            "managers": managers_list,
            "employees": employees,
            "tickets": paginated_tickets,
            "total_filtered_tickets": total_filtered_tickets,
            "page": page,
            "total_pages": total_pages,
            "users_list": users_list,
            "total_users": total_users,
            "active_users": active_users,
            "inactive_users": inactive_users,
            "dept_stats": dept_stats,
            "avg_resolution": avg_resolution_str,
            "avg_approval": avg_approval_str,
            "tech_workload": tech_workload_list,
            "top_creators": top_creators,
            "top_categories": top_categories,
            # بيانات الشارتات لتمريرها في JS
            "chart_status_labels": chart_status_labels,
            "chart_status_data": chart_status_data,
            "chart_priority_labels": chart_priority_labels,
            "chart_priority_data": chart_priority_data,
            "chart_dept_labels": chart_dept_labels,
            "chart_dept_data": chart_dept_data,
            "chart_daily_labels": chart_daily_labels,
            "chart_daily_data": chart_daily_data,
            "chart_monthly_labels": chart_monthly_labels,
            "chart_monthly_data": chart_monthly_data
        }
    )

@router.get("/export/excel")
def export_reports_excel(
    request: Request,
    report_type: str = "tickets",
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    department: Optional[str] = None,
    category: Optional[str] = None,
    status_val: Optional[str] = None,
    priority: Optional[str] = None,
    assigned_to_id: Optional[int] = None,
    manager_id: Optional[int] = None,
    user_id: Optional[int] = None,
    db: Session = Depends(get_db)
):
    user = get_reports_authorized_user(request, db)
    
    # تصفية وجلب البيانات الفعلية المصدرة بناءً على الفلاتر
    tickets_query = build_filtered_ticket_query(
        db, user, date_from, date_to, department, category, status_val, priority, assigned_to_id, manager_id, user_id
    )
    tickets = tickets_query.order_by(Ticket.created_at.desc()).all()

    # إنشاء ملف Excel
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "تقرير التذاكر"
    ws.views.sheetView[0].showGridLines = True
    ws.sheet_properties.tabColor = "2563EB"
    
    # تحديد اتجاه RTL لملف الإكسيل ليطابق اللغة العربية بشكل احترافي
    ws.sheet_view.rightToLeft = True

    # الأنماط والتصميم (Styles)
    font_family = "Segoe UI"
    title_font = Font(name=font_family, size=16, bold=True, color="1E293B")
    subtitle_font = Font(name=font_family, size=11, italic=True, color="64748B")
    filter_font = Font(name=font_family, size=10, bold=True, color="475569")
    header_font = Font(name=font_family, size=11, bold=True, color="FFFFFF")
    data_font = Font(name=font_family, size=10, color="0F172A")
    meta_font = Font(name=font_family, size=9, color="475569")

    header_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid") # كحلي داكن فاخر
    zebra_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid") # رمادي فاتح مريح للعين
    filter_fill = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")

    thin_border = Border(
        left=Side(style='thin', color='CBD5E1'),
        right=Side(style='thin', color='CBD5E1'),
        top=Side(style='thin', color='CBD5E1'),
        bottom=Side(style='thin', color='CBD5E1')
    )

    # 1. الهيدر والمقدمة للتقرير
    ws['A1'] = "شركة الحلول الرقمية المتميزة للدعم الفني"
    ws['A1'].font = title_font
    ws.merge_cells('A1:I1')
    
    report_title_str = "تقرير تذاكر الدعم الفني المفلتر" if report_type == "tickets" else "تقرير الإحصائيات والأداء العام"
    ws['A2'] = f"عنوان التقرير: {report_title_str}"
    ws['A2'].font = Font(name=font_family, size=13, bold=True, color="2563EB")
    ws.merge_cells('A2:I2')

    ws['A3'] = f"تاريخ الاستخراج: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}  |  مستخرج بواسطة: {user.full_name} ({user.role})"
    ws['A3'].font = meta_font
    ws.merge_cells('A3:I3')

    # عرض الفلاتر المطبقة
    filters_text = f"الفلاتر المطبقة: من تاريخ ({date_from or 'الكل'}) | إلى تاريخ ({date_to or 'الكل'})"
    if department and department != 'all': filters_text += f" | القسم: ({department})"
    if category and category != 'all': filters_text += f" | التصنيف: ({category})"
    if status_val and status_val != 'all': filters_text += f" | الحالة: ({status_val})"
    if priority and priority != 'all': filters_text += f" | الأولوية: ({priority})"
    
    ws['A4'] = filters_text
    ws['A4'].font = subtitle_font
    ws.merge_cells('A4:I4')

    ws.row_dimensions[1].height = 25
    ws.row_dimensions[2].height = 20
    ws.row_dimensions[3].height = 18
    ws.row_dimensions[4].height = 18

    # سطر فارغ للفصل
    start_row = 6

    if report_type == "tickets":
        # ترويسة الجدول
        headers = ["رقم التذكرة", "عنوان التذكرة", "تصنيف المشكلة", "الأولوية", "حالة الطلب", "مقدم الطلب", "القسم", "المهندس المسؤول", "تاريخ الإنشاء"]
        for col_idx, text in enumerate(headers, 1):
            cell = ws.cell(row=start_row, column=col_idx, value=text)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cell.border = thin_border
            
        ws.row_dimensions[start_row].height = 28

        # تعبئة البيانات للتذاكر
        for idx, t in enumerate(tickets, 1):
            current_row = start_row + idx
            ws.cell(row=current_row, column=1, value=t.id)
            ws.cell(row=current_row, column=2, value=t.title)
            ws.cell(row=current_row, column=3, value=t.ticket_type)
            ws.cell(row=current_row, column=4, value=t.priority)
            ws.cell(row=current_row, column=5, value=t.status)
            ws.cell(row=current_row, column=6, value=t.creator.full_name if t.creator else "غير معروف")
            ws.cell(row=current_row, column=7, value=t.creator.department if t.creator else "N/A")
            ws.cell(row=current_row, column=8, value=t.assigned_to.full_name if t.assigned_to else "غير معين")
            ws.cell(row=current_row, column=9, value=t.created_at.strftime('%Y-%m-%d %H:%M'))

            # تنسيق سطر البيانات وزيبرا فيل للأسطر الفردية
            for col_idx in range(1, 10):
                c = ws.cell(row=current_row, column=col_idx)
                c.font = data_font
                c.border = thin_border
                c.alignment = Alignment(horizontal="right" if col_idx == 2 else "center", vertical="center")
                if idx % 2 == 0:
                    c.fill = zebra_fill
            
            ws.row_dimensions[current_row].height = 22
            
    else:
        # تصدير تقرير المستخدمين وإحصائيات الأداء في شيت آخر أو شكل جدول ملخص
        users_query = db.query(User)
        if user.role == UserRole.MANAGER.value:
            users_query = users_query.filter(User.department == user.department)
        users = users_query.order_by(User.full_name).all()

        headers = ["الاسم الكامل", "اسم المستخدم", "القسم", "الصلاحية في النظام", "المدير المباشر", "الحالة"]
        for col_idx, text in enumerate(headers, 1):
            cell = ws.cell(row=start_row, column=col_idx, value=text)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = thin_border
            
        ws.row_dimensions[start_row].height = 28

        for idx, u in enumerate(users, 1):
            current_row = start_row + idx
            ws.cell(row=current_row, column=1, value=u.full_name)
            ws.cell(row=current_row, column=2, value=u.username)
            ws.cell(row=current_row, column=3, value=u.department)
            ws.cell(row=current_row, column=4, value=u.role)
            ws.cell(row=current_row, column=5, value=u.manager.full_name if u.manager else "لا يوجد")
            ws.cell(row=current_row, column=6, value="نشط ومفعّل" if u.is_active else "معطّل")

            for col_idx in range(1, 7):
                c = ws.cell(row=current_row, column=col_idx)
                c.font = data_font
                c.border = thin_border
                c.alignment = Alignment(horizontal="center", vertical="center")
                if idx % 2 == 0:
                    c.fill = zebra_fill
                    
            ws.row_dimensions[current_row].height = 22

    # ضبط العرض التلقائي للأعمدة بطريقة ذكية لمنع تقطع الكلمات (Auto-fit Columns)
    for col in ws.columns:
        max_len = 0
        col_letter = get_column_letter(col[0].column)
        for cell in col:
            val = str(cell.value or '')
            # تعويض عن الأحرف العربية لأن طولها يختلف بالتنسيق
            val_len = len(val.encode('utf-8')) / 2 if val else 0
            if val_len > max_len:
                max_len = val_len
        # إضافة هامش أمان
        ws.column_dimensions[col_letter].width = max(max_len + 4, 12)

    # حفظ الملف في بافر وإرساله مباشرة للاستجابة
    output = io.BytesIO()
    wb.save(output)
    output.seek(0)

    filename = f"IT_HelpDesk_Report_{datetime.now().strftime('%Y%m%d_%H%M')}.xlsx"
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )

@router.get("/print", response_class=HTMLResponse)
def print_report_preview(
    request: Request,
    report_type: str = "tickets",
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    department: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    status_val: Optional[str] = Query(None),
    priority: Optional[str] = Query(None),
    assigned_to_id: Optional[int] = Query(None),
    manager_id: Optional[int] = Query(None),
    user_id: Optional[int] = Query(None),
    db: Session = Depends(get_db)
):
    """
    نافذة عرض الطباعة والتصدير لـ PDF المصممة خصيصاً لتكون جاهزة للطباعة أو الحفظ كـ PDF
    باستخدام محرك طباعة المتصفح للحصول على جودة فائقة وصيغة عربية مثالية.
    """
    user = get_reports_authorized_user(request, db)
    
    tickets_query = build_filtered_ticket_query(
        db, user, date_from, date_to, department, category, status_val, priority, assigned_to_id, manager_id, user_id
    )
    tickets = tickets_query.order_by(Ticket.created_at.desc()).all()
    total_tickets = len(tickets)

    users_query = db.query(User)
    if user.role == UserRole.MANAGER.value:
        users_query = users_query.filter(User.department == user.department)
    users_list = users_query.order_by(User.full_name).all()

    # حساب إحصائيات سريعة للطباعة
    open_count = sum([1 for t in tickets if t.status == TicketStatus.NEW.value])
    in_progress_count = sum([1 for t in tickets if t.status == TicketStatus.IN_PROGRESS.value])
    completed_count = sum([1 for t in tickets if t.status in [TicketStatus.COMPLETED.value, TicketStatus.CLOSED.value]])

    # جلب تفاصيل الفلاتر المكتوبة لعرضها في الهيدر
    selected_tech = db.query(User).filter(User.id == assigned_to_id).first() if assigned_to_id else None
    selected_emp = db.query(User).filter(User.id == user_id).first() if user_id else None

    return templates.TemplateResponse(
        request,
        "reports_print.html",
        {
            "current_user": user,
            "report_type": report_type,
            "tickets": tickets,
            "total_tickets": total_tickets,
            "users_list": users_list,
            "open_count": open_count,
            "in_progress_count": in_progress_count,
            "completed_count": completed_count,
            "date_from": date_from,
            "date_to": date_to,
            "department": department if department and department != 'all' else 'كل الأقسام',
            "category": category if category and category != 'all' else 'كل التصنيفات',
            "status_val": status_val if status_val and status_val != 'all' else 'كل الحالات',
            "priority": priority if priority and priority != 'all' else 'كل الأولويات',
            "assigned_tech": selected_tech.full_name if selected_tech else 'الكل',
            "selected_emp": selected_emp.full_name if selected_emp else 'الكل',
            "generated_at": datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        }
    )
