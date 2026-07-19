from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session
from typing import Optional
from app.core.database import get_db
from app.auth.security import decode_access_token
from app.models.user import User

def get_current_user_from_token(request: Request, db: Session = Depends(get_db)) -> Optional[User]:
    """
    استخراج المستخدم الحالي من الكوكي (cookie) المخزن في متصفح العميل
    """
    token = request.cookies.get("access_token")
    if not token:
        return None
    
    import urllib.parse
    token = urllib.parse.unquote(token)
    
    if token.startswith("Bearer "):
        token = token[7:]
        
    payload = decode_access_token(token)
    if not payload:
        return None
        
    username = payload.get("sub")
    if not username:
        return None
        
    user = db.query(User).filter(User.username == username).first()
    if user and not user.is_active:
        return None
    return user

def get_current_active_user(request: Request, db: Session = Depends(get_db)) -> User:
    """
    الحصول على المستخدم النشط الحالي. وإذا كان غير مسجل الدخول، يرمي استثناء 401
    """
    user = get_current_user_from_token(request, db)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="يجب تسجيل الدخول للوصول لهذه الصفحة"
        )
    return user

class RoleChecker:
    """
    كلاس لفحص صلاحية المستخدم والتحقق من دوره (User, Manager, IT Support, Admin)
    """
    def __init__(self, allowed_roles: list[str]):
        self.allowed_roles = allowed_roles

    def __call__(self, user: User = Depends(get_current_active_user)) -> User:
        if user.role not in self.allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="ليس لديك الصلاحية الكافية لزيارة هذا القسم"
            )
        return user
