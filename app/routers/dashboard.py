from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.auth.dependencies import get_current_user_from_token
from app.services.ticket_service import TicketService
from app.models.ticket import TicketStatus

templates = Jinja2Templates(directory="app/templates")

router = APIRouter(tags=["Dashboard"])

@router.get("/", response_class=HTMLResponse)
def dashboard_home(request: Request, db: Session = Depends(get_db)):
    """
    الصفحة الرئيسية للوحة التحكم (Dashboard)
    """
    # التحقق من تسجيل دخول المستخدم، إن لم يكن كذلك نوجهه لصفحة الدخول
    user = get_current_user_from_token(request, db)
    if not user:
        return RedirectResponse(url="/auth/login", status_code=status.HTTP_303_SEE_OTHER)
        
    # جلب التذاكر المتاحة للمستخدم الحالي بناءً على دوره
    tickets = TicketService.get_tickets_for_user(db, user)
    
    # حساب الإحصائيات ديناميكياً من التذاكر المتاحة له
    open_statuses = [TicketStatus.NEW.value, TicketStatus.IN_PROGRESS.value, TicketStatus.PENDING_APPROVAL.value]
    closed_statuses = [TicketStatus.CLOSED.value, TicketStatus.COMPLETED.value]
    
    total_open = sum(1 for t in tickets if t.status in open_statuses)
    total_closed = sum(1 for t in tickets if t.status in closed_statuses)
    total_new = sum(1 for t in tickets if t.status == TicketStatus.NEW.value)
    total_pending = sum(1 for t in tickets if t.status == TicketStatus.PENDING_APPROVAL.value)
    
    # جلب آخر 5 تذاكر تم تحديثها أو إنشاؤها
    recent_tickets = tickets[:10]
    
    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {
            "current_user": user,
            "tickets": tickets,
            "recent_tickets": recent_tickets,
            "total_open": total_open,
            "total_closed": total_closed,
            "total_new": total_new,
            "total_pending": total_pending
        }
    )
