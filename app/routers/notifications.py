import re
import urllib.parse
from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect, Request, status, Form
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from typing import Optional

from app.core.database import get_db
from app.auth.dependencies import get_current_user_from_token
from app.services.notification_service import NotificationService, manager
from app.auth.security import decode_access_token
from app.models.user import User

templates = Jinja2Templates(directory="app/templates")
router = APIRouter(prefix="/notifications", tags=["Notifications"])

@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket, db: Session = Depends(get_db)):
    """
    نقطة اتصال WebSocket لتلقي الإشعارات اللحظية فوراُ دون الحاجة لتحديث الصفحة
    """
    token = websocket.cookies.get("access_token")
    if not token:
        cookie_header = websocket.headers.get("cookie")
        if cookie_header:
            match = re.search(r"access_token=([^;]+)", cookie_header)
            if match:
                token = match.group(1)
                
    if not token:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return
        
    token = urllib.parse.unquote(token)
    if token.startswith("Bearer "):
        token = token[7:]
        
    payload = decode_access_token(token)
    if not payload:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return
        
    username = payload.get("sub")
    user = db.query(User).filter(User.username == username).first()
    if not user or not user.is_active:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return
        
    await manager.connect(user.id, websocket)
    try:
        while True:
            # الانتظار لإبقاء القناة مفتوحة، يمكن تلقي أي إشارات Ping/Pong للحفاظ على الاتصال
            data = await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(user.id, websocket)

@router.get("", response_class=HTMLResponse)
def view_all_notifications_page(request: Request, db: Session = Depends(get_db)):
    """
    عرض صفحة كافة الإشعارات (المخزن الدائم)
    """
    user = get_current_user_from_token(request, db)
    if not user:
        return RedirectResponse(url="/auth/login", status_code=status.HTTP_303_SEE_OTHER)
        
    notifications = NotificationService.get_all_notifications(db, user.id)
    return templates.TemplateResponse(
        request,
        "notifications.html",
        {
            "current_user": user,
            "notifications": notifications
        }
    )

@router.get("/settings", response_class=HTMLResponse)
def view_settings_page(request: Request, db: Session = Depends(get_db)):
    """
    عرض صفحة إعدادات التنبيهات
    """
    user = get_current_user_from_token(request, db)
    if not user:
        return RedirectResponse(url="/auth/login", status_code=status.HTTP_303_SEE_OTHER)
        
    user_settings = NotificationService.get_or_create_settings(db, user.id)
    return templates.TemplateResponse(
        request,
        "notification_settings.html",
        {
            "current_user": user,
            "settings": user_settings,
            "success": None
        }
    )

@router.post("/settings", response_class=HTMLResponse)
def save_settings(
    request: Request,
    browser_notifications: Optional[str] = Form(None),
    in_app_notifications: Optional[str] = Form(None),
    sound_notifications: Optional[str] = Form(None),
    db: Session = Depends(get_db)
):
    """
    حفظ إعدادات التنبيهات الجديدة للمستخدم
    """
    user = get_current_user_from_token(request, db)
    if not user:
        return RedirectResponse(url="/auth/login", status_code=status.HTTP_303_SEE_OTHER)
        
    browser = True if browser_notifications else False
    in_app = True if in_app_notifications else False
    sound = True if sound_notifications else False
    
    user_settings = NotificationService.update_settings(db, user.id, browser, in_app, sound)
    return templates.TemplateResponse(
        request,
        "notification_settings.html",
        {
            "current_user": user,
            "settings": user_settings,
            "success": "تم حفظ الإعدادات بنجاح!"
        }
    )

@router.get("/api/unread-count")
def get_unread_count(request: Request, db: Session = Depends(get_db)):
    """
    جلب عدد التنبيهات غير المقروءة (JSON)
    """
    user = get_current_user_from_token(request, db)
    if not user:
        return JSONResponse(status_code=401, content={"error": "Unauthorized"})
        
    count = NotificationService.get_unread_count(db, user.id)
    return {"unread_count": count}

@router.get("/api/recent")
def get_recent(request: Request, limit: int = 10, db: Session = Depends(get_db)):
    """
    جلب التنبيهات العشرة الأخيرة لعرضها في منسدلة الجرس (JSON)
    """
    user = get_current_user_from_token(request, db)
    if not user:
        return JSONResponse(status_code=401, content={"error": "Unauthorized"})
        
    notifications = NotificationService.get_recent_notifications(db, user.id, limit)
    unread_count = NotificationService.get_unread_count(db, user.id)
    
    data = []
    for n in notifications:
        data.append({
            "id": n.id,
            "title": n.title,
            "message": n.message,
            "notification_type": n.notification_type,
            "related_ticket_id": n.related_ticket_id,
            "is_read": n.is_read,
            "created_at": n.created_at.strftime("%Y-%m-%d %H:%M:%S")
        })
        
    return {
        "notifications": data,
        "unread_count": unread_count
    }

@router.post("/api/{notification_id}/read")
def mark_read(notification_id: int, request: Request, db: Session = Depends(get_db)):
    """
    تحديد إشعار كـ مقروء (JSON)
    """
    user = get_current_user_from_token(request, db)
    if not user:
        return JSONResponse(status_code=401, content={"error": "Unauthorized"})
        
    success = NotificationService.mark_as_read(db, user.id, notification_id)
    return {"success": success}

@router.post("/api/{notification_id}/delete")
def delete_notification(notification_id: int, request: Request, db: Session = Depends(get_db)):
    """
    حذف إشعار معين (JSON)
    """
    user = get_current_user_from_token(request, db)
    if not user:
        return JSONResponse(status_code=401, content={"error": "Unauthorized"})
        
    success = NotificationService.delete_notification(db, user.id, notification_id)
    return {"success": success}

@router.post("/api/read-all")
def mark_all_read(request: Request, db: Session = Depends(get_db)):
    """
    تحديد كافة الإشعارات كـ مقروءة (JSON)
    """
    user = get_current_user_from_token(request, db)
    if not user:
        return JSONResponse(status_code=401, content={"error": "Unauthorized"})
        
    count = NotificationService.mark_all_as_read(db, user.id)
    return {"success": True, "marked_count": count}

@router.post("/api/delete-all")
def delete_all(request: Request, db: Session = Depends(get_db)):
    """
    حذف كافة الإشعارات بشكل نهائي (JSON)
    """
    user = get_current_user_from_token(request, db)
    if not user:
        return JSONResponse(status_code=401, content={"error": "Unauthorized"})
        
    count = NotificationService.delete_all_notifications(db, user.id)
    return {"success": True, "deleted_count": count}

