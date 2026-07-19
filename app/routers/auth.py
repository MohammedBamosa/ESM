from fastapi import APIRouter, Depends, HTTPException, Request, Form, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from typing import Optional
from app.core.database import get_db
from app.auth.dependencies import get_current_user_from_token, get_current_active_user
from app.auth.security import create_access_token
from app.services.auth_service import AuthService
from app.services.notification_service import NotificationService
from app.schemas.user import UserCreate
from app.models.user import User, UserRole
from app.models.ticket import Ticket, Comment
from app.auth.hashing import Hasher

# تهيئة Jinja2 لقراءة قوالب الـ HTML من مجلد templates
templates = Jinja2Templates(directory="app/templates")

router = APIRouter(prefix="/auth", tags=["Authentication"])

@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request, db: Session = Depends(get_db)):
    """
    صفحة تسجيل الدخول
    """
    # إذا كان المستخدم مسجلاً دخوله بالفعل، نقوم بتوجيهه للوحة التحكم
    user = get_current_user_from_token(request, db)
    if user:
        return RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)
        
    return templates.TemplateResponse(request, "login.html", {"error": None})

@router.post("/login")
def login(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db)
):
    """
    معالجة طلب تسجيل الدخول ووضع الـ Access Token في الكوكي
    """
    user = AuthService.authenticate_user(db, username, password)
    if not user:
        # إذا كانت البيانات خاطئة، نرجع صفحة الدخول مع رسالة الخطأ
        return templates.TemplateResponse(
            request,
            "login.html",
            {"error": "اسم المستخدم أو كلمة المرور غير صحيحة"}
        )
    if not user.is_active:
        return templates.TemplateResponse(
            request,
            "login.html",
            {"error": "هذا الحساب معطل حالياً. الرجاء التواصل مع مسؤول النظام."}
        )
    
    # إنشاء توكن الوصول
    access_token = create_access_token(data={"sub": user.username})
    
    # توجيه المستخدم إلى الصفحة الرئيسية (لوحة التحكم) مع تعيين الكوكي
    response = RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)
    # تعيين الكوكي بشكل آمن (HttpOnly) و SameSite=None لمنع المشاكل داخل iframe
    response.set_cookie(
        key="access_token",
        value=f"Bearer {access_token}",
        httponly=True,
        max_age=1440 * 60,  # 24 ساعة بالثواني
        samesite="none",
        secure=True
    )
    return response

@router.get("/register", response_class=HTMLResponse)
def register_page(request: Request, db: Session = Depends(get_db)):
    """
    صفحة إنشاء مستخدم جديد (متاحة للجميع لغرض التجربة والتعلم)
    """
    user = get_current_user_from_token(request, db)
    managers = db.query(User).filter(User.role == UserRole.MANAGER.value).all()
    return templates.TemplateResponse(request, "register.html", {"current_user": user, "managers": managers, "error": None, "success": None})

@router.post("/register")
def register(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    full_name: str = Form(...),
    department: str = Form(...),
    role: str = Form(...),
    manager_id: Optional[int] = Form(None),
    db: Session = Depends(get_db)
):
    """
    معالجة طلب إنشاء مستخدم جديد
    """
    current_user = get_current_user_from_token(request, db)
    managers = db.query(User).filter(User.role == UserRole.MANAGER.value).all()
    try:
        # If manager_id is 0 or empty, convert to None
        if manager_id == 0 or manager_id == "":
            manager_id = None
            
        user_in = UserCreate(
            username=username,
            password=password,
            full_name=full_name,
            department=department,
            role=role,
            manager_id=manager_id
        )
        AuthService.create_user(db, user_in)
        return templates.TemplateResponse(
            request,
            "register.html",
            {
                "current_user": current_user,
                "managers": managers,
                "success": "تم إنشاء الحساب بنجاح! يمكنك الآن تسجيل الدخول.",
                "error": None
            }
        )
    except ValueError as e:
        return templates.TemplateResponse(
            request,
            "register.html",
            {
                "current_user": current_user,
                "managers": managers,
                "error": str(e),
                "success": None
            }
        )

@router.get("/logout")
def logout():
    """
    تسجيل الخروج وحذف الكوكي الخاص بجلسة المستخدم
    """
    response = RedirectResponse(url="/auth/login", status_code=status.HTTP_303_SEE_OTHER)
    response.delete_cookie(
        key="access_token",
        samesite="none",
        secure=True
    )
    return response

@router.get("/profile", response_class=HTMLResponse)
def profile_page(request: Request, db: Session = Depends(get_db)):
    """
    الملف الشخصي وتغيير كلمة المرور
    """
    user = get_current_user_from_token(request, db)
    if not user:
        return RedirectResponse(url="/auth/login", status_code=status.HTTP_303_SEE_OTHER)
        
    return templates.TemplateResponse(request, "profile.html", {"current_user": user, "error": None, "success": None})

@router.post("/profile")
def change_password(
    request: Request,
    current_password: str = Form(...),
    new_password: str = Form(...),
    db: Session = Depends(get_db)
):
    """
    معالجة طلب تغيير كلمة المرور
    """
    user = get_current_user_from_token(request, db)
    if not user:
        return RedirectResponse(url="/auth/login", status_code=status.HTTP_303_SEE_OTHER)
        
    # التحقق من كلمة المرور الحالية
    if not AuthService.authenticate_user(db, user.username, current_password):
        return templates.TemplateResponse(
            request,
            "profile.html",
            {"current_user": user, "error": "كلمة المرور الحالية خاطئة", "success": None}
        )
        
    # تحديث كلمة المرور
    AuthService.change_password(db, user.id, new_password)
    NotificationService.notify_password_reset(db, user)
    return templates.TemplateResponse(
        request,
        "profile.html",
        {"current_user": user, "success": "تم تغيير كلمة المرور بنجاح", "error": None}
    )


@router.get("/admin/users", response_class=HTMLResponse)
def admin_users_page(
    request: Request,
    search: Optional[str] = None,
    department: Optional[str] = None,
    role: Optional[str] = None,
    status: Optional[str] = None,
    db: Session = Depends(get_db)
):
    """
    صفحة إدارة المستخدمين لمدير النظام
    """
    user = get_current_user_from_token(request, db)
    if not user or user.role != UserRole.ADMIN.value:
        raise HTTPException(status_code=403, detail="هذه الصفحة متوفرة لمدير النظام فقط")
        
    query = db.query(User)
    
    # تطبيق فلترة البحث
    if search:
        search_term = f"%{search}%"
        query = query.filter(
            (User.username.like(search_term)) |
            (User.full_name.like(search_term)) |
            (User.department.like(search_term))
        )
        
    # تطبيق فلترة القسم
    if department and department != "all":
        query = query.filter(User.department == department)
        
    # تطبيق فلترة الصلاحية (الدور)
    if role and role != "all":
        query = query.filter(User.role == role)
        
    # تطبيق فلترة الحالة (نشط/معطل)
    if status == "active":
        query = query.filter(User.is_active == True)
    elif status == "inactive":
        query = query.filter(User.is_active == False)
        
    all_users = query.order_by(User.id.asc()).all()
    managers = db.query(User).filter(User.role == UserRole.MANAGER.value, User.is_active == True).all()
    
    return templates.TemplateResponse(
        request,
        "admin_users.html",
        {
            "current_user": user,
            "users": all_users,
            "managers": managers,
            "search_query": search or "",
            "selected_department": department or "all",
            "selected_role": role or "all",
            "selected_status": status or "all",
            "error": None,
            "success": None
        }
    )


@router.post("/admin/users/create")
def admin_create_user(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    full_name: str = Form(...),
    department: str = Form(...),
    role: str = Form(...),
    manager_id: Optional[int] = Form(None),
    db: Session = Depends(get_db)
):
    """
    معالجة طلب إنشاء مستخدم جديد من قبل مدير النظام
    """
    user = get_current_user_from_token(request, db)
    if not user or user.role != UserRole.ADMIN.value:
        raise HTTPException(status_code=403, detail="هذه العملية متوفرة لمدير النظام فقط")
        
    all_users = db.query(User).order_by(User.id.asc()).all()
    managers = db.query(User).filter(User.role == UserRole.MANAGER.value).all()
    
    try:
        existing_user = db.query(User).filter(User.username == username).first()
        if existing_user:
            raise ValueError("اسم المستخدم هذا مسجل بالفعل")
            
        hashed_password = Hasher.get_password_hash(password)
        
        # If manager_id is 0 or invalid, set to None
        if manager_id == 0 or manager_id == "" or manager_id is None:
            manager_id = None
            
        db_user = User(
            username=username,
            hashed_password=hashed_password,
            full_name=full_name,
            department=department,
            role=role,
            manager_id=manager_id
        )
        db.add(db_user)
        db.commit()
        db.refresh(db_user)
        NotificationService.notify_user_created(db, db_user)
        
        all_users = db.query(User).order_by(User.id.asc()).all()
        return templates.TemplateResponse(
            request,
            "admin_users.html",
            {
                "current_user": user,
                "users": all_users,
                "managers": managers,
                "success": "تم إنشاء حساب المستخدم بنجاح!",
                "error": None
            }
        )
    except Exception as e:
        return templates.TemplateResponse(
            request,
            "admin_users.html",
            {
                "current_user": user,
                "users": all_users,
                "managers": managers,
                "error": str(e),
                "success": None
            }
        )


@router.get("/admin/users/{user_id}/edit", response_class=HTMLResponse)
def admin_edit_user_page(user_id: int, request: Request, db: Session = Depends(get_db)):
    """
    صفحة تعديل بيانات مستخدم معين
    """
    user = get_current_user_from_token(request, db)
    if not user or user.role != UserRole.ADMIN.value:
        raise HTTPException(status_code=403, detail="هذه الصفحة متوفرة لمدير النظام فقط")
        
    target_user = db.query(User).filter(User.id == user_id).first()
    if not target_user:
        raise HTTPException(status_code=404, detail="المستخدم غير موجود")
        
    managers = db.query(User).filter(
        User.role == UserRole.MANAGER.value,
        User.id != user_id
    ).all()
    
    return templates.TemplateResponse(
        request,
        "admin_edit_user.html",
        {
            "current_user": user,
            "target_user": target_user,
            "managers": managers,
            "error": None,
            "success": None
        }
    )


@router.post("/admin/users/{user_id}/edit")
def admin_edit_user(
    user_id: int,
    request: Request,
    full_name: str = Form(...),
    department: str = Form(...),
    role: str = Form(...),
    manager_id: Optional[int] = Form(None),
    password: Optional[str] = Form(None),
    is_active: Optional[str] = Form(None),
    db: Session = Depends(get_db)
):
    """
    معالجة طلب تعديل بيانات مستخدم
    """
    user = get_current_user_from_token(request, db)
    if not user or user.role != UserRole.ADMIN.value:
        raise HTTPException(status_code=403, detail="هذه العملية متوفرة لمدير النظام فقط")
        
    target_user = db.query(User).filter(User.id == user_id).first()
    if not target_user:
        raise HTTPException(status_code=404, detail="المستخدم غير موجود")
        
    managers = db.query(User).filter(
        User.role == UserRole.MANAGER.value,
        User.id != user_id,
        User.is_active == True
    ).all()
    
    try:
        new_is_active = True if is_active in ["on", "true", "True"] else False
        
        # 1. منع تعطيل حساب المدير المسجل دخوله حالياً أو سحب صلاحية الأدمن منه
        if target_user.id == user.id:
            if not new_is_active:
                raise ValueError("لا يمكنك تعطيل حسابك الشخصي الذي تستخدمه حالياً لمنع إغلاق النظام.")
            if role != UserRole.ADMIN.value:
                raise ValueError("لا يمكنك سحب صلاحية مدير النظام (Admin) عن حسابك الشخصي لتفادي فقدان التحكم.")
                
        # 2. منع تعطيل حساب الأدمن النشط الأخير أو تغيير دوره
        if target_user.role == UserRole.ADMIN.value and target_user.is_active:
            # نريد معرفة عدد مدراء النظام الفعالين
            active_admins = db.query(User).filter(User.role == UserRole.ADMIN.value, User.is_active == True).all()
            if len(active_admins) <= 1:
                if not new_is_active:
                    raise ValueError("لا يمكن تعطيل هذا الحساب لأنه آخر حساب مدير نظام (Admin) نشط في النظام.")
                if role != UserRole.ADMIN.value:
                    raise ValueError("لا يمكن تغيير صلاحية هذا الحساب لأنه آخر حساب مدير نظام (Admin) نشط في النظام.")
                    
        target_user.full_name = full_name
        target_user.department = department
        target_user.role = role
        target_user.is_active = new_is_active
        
        if manager_id == 0 or manager_id == "" or manager_id is None:
            target_user.manager_id = None
        else:
            target_user.manager_id = int(manager_id)
            
        is_pwd_reset = False
        if password and password.strip():
            target_user.hashed_password = Hasher.get_password_hash(password)
            is_pwd_reset = True
            
        db.commit()
        db.refresh(target_user)
        if is_pwd_reset:
            NotificationService.notify_password_reset(db, target_user)
        
        return templates.TemplateResponse(
            request,
            "admin_edit_user.html",
            {
                "current_user": user,
                "target_user": target_user,
                "managers": managers,
                "success": "تم تحديث بيانات المستخدم بنجاح!",
                "error": None
            }
        )
    except Exception as e:
        return templates.TemplateResponse(
            request,
            "admin_edit_user.html",
            {
                "current_user": user,
                "target_user": target_user,
                "managers": managers,
                "error": str(e),
                "success": None
            }
        )


@router.post("/admin/users/{user_id}/delete")
def admin_delete_user(
    user_id: int,
    request: Request,
    db: Session = Depends(get_db)
):
    """
    معالجة طلب حذف مستخدم من قبل مدير النظام
    """
    user = get_current_user_from_token(request, db)
    if not user or user.role != UserRole.ADMIN.value:
        raise HTTPException(status_code=403, detail="هذه العملية متوفرة لمدير النظام فقط")
        
    all_users = db.query(User).order_by(User.id.asc()).all()
    managers = db.query(User).filter(User.role == UserRole.MANAGER.value, User.is_active == True).all()
    
    target_user = db.query(User).filter(User.id == user_id).first()
    if not target_user:
        raise HTTPException(status_code=404, detail="المستخدم غير موجود")
        
    try:
        # 1. منع حذف الحساب الحالي
        if target_user.id == user.id:
            raise ValueError("لا يمكنك حذف حسابك الشخصي الذي تستخدمه حالياً لمنع إغلاق النظام.")
            
        # 2. منع حذف الأدمن النشط الأخير
        if target_user.role == UserRole.ADMIN.value:
            active_admins = db.query(User).filter(User.role == UserRole.ADMIN.value, User.is_active == True).all()
            if len(active_admins) <= 1:
                raise ValueError("لا يمكن حذف هذا الحساب لأنه آخر حساب مدير نظام (Admin) نشط في النظام.")
                
        # 3. الحفاظ على سجل التذاكر وعدم ترك تذاكر يتيمة
        has_tickets = db.query(Ticket).filter(Ticket.user_id == user_id).first() is not None
        has_comments = db.query(Comment).filter(Comment.user_id == user_id).first() is not None
        
        if has_tickets or has_comments:
            # إذا كان لديه تاريخ تذاكر، نقوم بتعطيل الحساب وتسميته باسم يدل على الأرشفة للحفاظ على البيانات التاريخية
            target_user.is_active = False
            if not target_user.full_name.startswith("[معطل/مؤرشف]"):
                target_user.full_name = f"[معطل/مؤرشف] {target_user.full_name}"
            db.commit()
            
            all_users = db.query(User).order_by(User.id.asc()).all()
            return templates.TemplateResponse(
                request,
                "admin_users.html",
                {
                    "current_user": user,
                    "users": all_users,
                    "managers": managers,
                    "search_query": "",
                    "selected_department": "all",
                    "selected_role": "all",
                    "selected_status": "all",
                    "success": f"تم تعطيل وأرشفة المستخدم '{target_user.username}' بنجاح للحفاظ على سجلات التذاكر والتعليقات المرتبطة به.",
                    "error": None
                }
            )
            
        # 4. إذا لم يكن لديه سجلات، نحذفه نهائياً
        db.delete(target_user)
        db.commit()
        
        all_users = db.query(User).order_by(User.id.asc()).all()
        return templates.TemplateResponse(
            request,
            "admin_users.html",
            {
                "current_user": user,
                "users": all_users,
                "managers": managers,
                "search_query": "",
                "selected_department": "all",
                "selected_role": "all",
                "selected_status": "all",
                "success": "تم حذف حساب المستخدم نهائياً بنجاح لعدم وجود تذاكر أو تعليقات مرتبطة به.",
                "error": None
            }
        )
    except Exception as e:
        return templates.TemplateResponse(
            request,
            "admin_users.html",
            {
                "current_user": user,
                "users": all_users,
                "managers": managers,
                "search_query": "",
                "selected_department": "all",
                "selected_role": "all",
                "selected_status": "all",
                "error": str(e),
                "success": None
            }
        )


@router.post("/admin/users/{user_id}/reset-password")
def admin_reset_password(
    user_id: int,
    request: Request,
    new_password: str = Form(...),
    db: Session = Depends(get_db)
):
    """
    إعادة تعيين كلمة المرور لمستخدم من قبل مدير النظام مباشرة
    """
    user = get_current_user_from_token(request, db)
    if not user or user.role != UserRole.ADMIN.value:
        raise HTTPException(status_code=403, detail="هذه العملية متوفرة لمدير النظام فقط")
        
    all_users = db.query(User).order_by(User.id.asc()).all()
    managers = db.query(User).filter(User.role == UserRole.MANAGER.value, User.is_active == True).all()
    
    target_user = db.query(User).filter(User.id == user_id).first()
    if not target_user:
        raise HTTPException(status_code=404, detail="المستخدم غير موجود")
        
    try:
        if not new_password or not new_password.strip():
            raise ValueError("يجب إدخال كلمة مرور جديدة صالحة.")
            
        target_user.hashed_password = Hasher.get_password_hash(new_password)
        db.commit()
        
        return templates.TemplateResponse(
            request,
            "admin_users.html",
            {
                "current_user": user,
                "users": all_users,
                "managers": managers,
                "search_query": "",
                "selected_department": "all",
                "selected_role": "all",
                "selected_status": "all",
                "success": f"تمت إعادة تعيين كلمة المرور للمستخدم '{target_user.username}' بنجاح!",
                "error": None
            }
        )
    except Exception as e:
        return templates.TemplateResponse(
            request,
            "admin_users.html",
            {
                "current_user": user,
                "users": all_users,
                "managers": managers,
                "search_query": "",
                "selected_department": "all",
                "selected_role": "all",
                "selected_status": "all",
                "error": str(e),
                "success": None
            }
        )


@router.post("/admin/users/{user_id}/toggle-status")
def admin_toggle_status(
    user_id: int,
    request: Request,
    db: Session = Depends(get_db)
):
    """
    تفعيل أو تعطيل حساب المستخدم بنقرة واحدة من لوحة التحكم
    """
    user = get_current_user_from_token(request, db)
    if not user or user.role != UserRole.ADMIN.value:
        raise HTTPException(status_code=403, detail="هذه العملية متوفرة لمدير النظام فقط")
        
    all_users = db.query(User).order_by(User.id.asc()).all()
    managers = db.query(User).filter(User.role == UserRole.MANAGER.value, User.is_active == True).all()
    
    target_user = db.query(User).filter(User.id == user_id).first()
    if not target_user:
        raise HTTPException(status_code=404, detail="المستخدم غير موجود")
        
    try:
        # 1. منع تعطيل الحساب الحالي
        if target_user.id == user.id:
            raise ValueError("لا يمكنك تعطيل حسابك الشخصي الذي تستخدمه حالياً لتفادي تسجيل الخروج.")
            
        # 2. منع تعطيل الأدمن النشط الأخير
        if target_user.role == UserRole.ADMIN.value and target_user.is_active:
            active_admins = db.query(User).filter(User.role == UserRole.ADMIN.value, User.is_active == True).all()
            if len(active_admins) <= 1:
                raise ValueError("لا يمكن تعطيل هذا الحساب لأنه آخر حساب مدير نظام (Admin) نشط في النظام.")
                
        target_user.is_active = not target_user.is_active
        db.commit()
        
        all_users = db.query(User).order_by(User.id.asc()).all()
        status_str = "تفعيل" if target_user.is_active else "تعطيل"
        return templates.TemplateResponse(
            request,
            "admin_users.html",
            {
                "current_user": user,
                "users": all_users,
                "managers": managers,
                "search_query": "",
                "selected_department": "all",
                "selected_role": "all",
                "selected_status": "all",
                "success": f"تم {status_str} حساب المستخدم '{target_user.username}' بنجاح!",
                "error": None
            }
        )
    except Exception as e:
        return templates.TemplateResponse(
            request,
            "admin_users.html",
            {
                "current_user": user,
                "users": all_users,
                "managers": managers,
                "search_query": "",
                "selected_department": "all",
                "selected_role": "all",
                "selected_status": "all",
                "error": str(e),
                "success": None
            }
        )
