import os
from fastapi import FastAPI, Request, status
from fastapi.staticfiles import StaticFiles
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import Base, engine, SessionLocal
from app.models.user import User, UserRole
from app.models.notification import Notification, NotificationSettings
from app.models.esm import Service, RequestType, FormField, Workflow, WorkflowStage, ApprovalRule, AssignmentRule, RolePermission
from app.auth.hashing import Hasher

# استيراد الموزعات (Routers)
from app.routers import auth, tickets, dashboard, reports, notifications, admin

# إنشاء الجداول في قاعدة بيانات SQLite تلقائياً عند التشغيل
Base.metadata.create_all(bind=engine)

# دالة بذر البيانات (Seed Data) لتجهيز حسابات تجريبية للمستخدم ونظام ESM
def seed_database():
    db = SessionLocal()
    try:
        # 1. حساب مدير النظام (Admin)
        admin_user = db.query(User).filter(User.username == "admin").first()
        if not admin_user:
            admin_user = User(
                username="admin",
                hashed_password=Hasher.get_password_hash("admin123"),
                full_name="مدير النظام (أبو فهد)",
                department="تقنية المعلومات",
                role=UserRole.ADMIN.value
            )
            db.add(admin_user)
            db.flush()
            
        # 2. حساب مدير قسم الموارد البشرية (Manager) لغرض اعتماد الطلبات الحساسة
        manager_user = db.query(User).filter(User.username == "manager").first()
        if not manager_user:
            manager_user = User(
                username="manager",
                hashed_password=Hasher.get_password_hash("manager123"),
                full_name="المدير المعتمد (أبو يوسف)",
                department="الموارد البشرية",
                role=UserRole.MANAGER.value
            )
            db.add(manager_user)
            db.flush()
            
        # 3. حساب مهندس دعم فني (IT Support) لحل المشاكل وتغيير الحالات
        support_user = db.query(User).filter(User.username == "support").first()
        if not support_user:
            support_user = User(
                username="support",
                hashed_password=Hasher.get_password_hash("support123"),
                full_name="مهندس الدعم (خالد)",
                department="تقنية المعلومات",
                role=UserRole.IT_SUPPORT.value
            )
            db.add(support_user)
            db.flush()
            
        # 4. حساب مستخدم عادي (User) لفتح الطلبات
        regular_user = db.query(User).filter(User.username == "user").first()
        if not regular_user:
            regular_user = User(
                username="user",
                hashed_password=Hasher.get_password_hash("user123"),
                full_name="مقدم الطلب (أحمد العلي)",
                department="المالية",
                role=UserRole.USER.value
            )
            db.add(regular_user)
            db.flush()
            
        db.commit()

        # بذر إعدادات نظام الـ ESM (الخدمات وسير العمل وحقول النماذج)
        # أ. بذر سير العمل الافتراضي (Workflow)
        default_wf = db.query(Workflow).filter(Workflow.name == "سير عمل الدعم الموحد").first()
        if not default_wf:
            default_wf = Workflow(
                name="سير عمل الدعم الموحد",
                description="سير العمل القياسي لتذاكر الدعم والطلبات الخدمية"
            )
            db.add(default_wf)
            db.flush()
            
            # بذر مراحل سير العمل
            stages = [
                ("جديد", "New", 1),
                ("قيد الموافقة", "Pending_Approval", 2),
                ("تم التعيين", "Assigned", 3),
                ("قيد التنفيذ", "In_Progress", 4),
                ("مكتمل", "Completed", 5),
                ("مغلق", "Closed", 6)
            ]
            for stage_name, status_val, order_num in stages:
                stage = WorkflowStage(
                    workflow_id=default_wf.id,
                    name=stage_name,
                    status_value=status_val,
                    stage_order=order_num
                )
                db.add(stage)
            db.flush()

        # ب. بذر الخدمات (Services)
        services_data = [
            ("تقنية المعلومات", "إدارة كافة طلبات الدعم الفني، العتاد، البرمجيات، الشبكات وحسابات المستخدمين", "bi-laptop"),
            ("الصيانة والتشغيل", "صيانة الأجهزة والمرافق، التكييف، الأثاث المكتبي وخدمات المباني", "bi-wrench"),
            ("الموارد البشرية", "خدمات الموظفين، خطابات التعريف، الإجازات وطلبات التوظيف والتدريب", "bi-people"),
            ("المشتريات وسلاسل الإمداد", "تأمين العروض والعتاد، طلبات الشراء اللوجستية وعلاقات الموردين", "bi-cart-fill"),
            ("المحاسبة والمالية", "مطالبات العهد، سلف الموظفين، الفواتير والتقارير المالية والتحليلات", "bi-cash-coin")
        ]
        
        for name, desc, icon in services_data:
            srv = db.query(Service).filter(Service.name == name).first()
            if not srv:
                srv = Service(name=name, description=desc, icon=icon, is_active=True)
                db.add(srv)
                db.flush()
                
                # ج. بذر أنواع الطلبات لكل خدمة
                if name == "تقنية المعلومات":
                    req_types = [
                        ("الدعم الفني والشبكات", "طلب الدعم والحل للمشاكل الفنية للعتاد والشبكة والإنترنت والطباعة", False, 1),
                        ("طلب صلاحية نظام ERP", "منح صلاحيات وتراخيص جديدة لموظف على النظام المحاسبي للشركة", True, 1),
                        ("طلب جهاز جديد", "تقديم طلب توفير لابتوب أو شاشة أو ملحقات لغرض أداء المهام الميدانية", True, 1)
                    ]
                elif name == "الصيانة والتشغيل":
                    req_types = [
                        ("صيانة طارئة للمرافق", "الإبلاغ عن أعطال طارئة كالتكييف، الكهرباء، أو المياه في المكاتب", False, 1),
                        ("طلب قطع غيار", "طلب شراء أو توفير قطع تبديلية معينة لتجهيز الآلات أو الأصول", True, 1)
                    ]
                elif name == "الموارد البشرية":
                    req_types = [
                        ("طلب إجازة دورية", "تقديم طلب الحصول على إجازة سنوية أو اضطرارية معتمدة", True, 1),
                        ("خطاب تعريف بالراتب", "إصدار وتصديق شهادة تعريف بالراتب موجهة لجهة حكومية أو بنكية", False, 1)
                    ]
                else:
                    req_types = [
                        ("طلبات الخدمة العامة", "طلب عام تابع للقسم الإداري لتسريع وسير المهام المعتادة", False, 1)
                    ]
                    
                for rt_name, rt_desc, req_app, app_lvls in req_types:
                    rt = RequestType(
                        service_id=srv.id,
                        name=rt_name,
                        description=rt_desc,
                        is_active=True,
                        workflow_id=default_wf.id if default_wf else None,
                        approval_required=req_app,
                        approval_levels=app_lvls
                    )
                    db.add(rt)
                    db.flush()
                    
                    # د. بذر حقول النماذج لكل نوع طلب
                    if rt_name == "طلب صلاحية نظام ERP":
                        fields = [
                            ("username", "اسم المستخدم المطلوب", "text", True, "", "", "مثال: ahmad_erp", "الاسم الرسمي على النظام المحاسبي", 1),
                            ("modules", "الموديولات المطلوبة", "dropdown", True, "", "المالية, المشتريات, المبيعات, المستودعات, شؤون الموظفين", "اختر النظام المطلوب", "", 2),
                            ("justification", "تبرير الطلب والصلاحيات", "richtext", True, "", "", "لماذا يحتاج الموظف هذه الصلاحية؟", "", 3)
                        ]
                    elif rt_name == "طلب جهاز جديد":
                        fields = [
                            ("device_type", "نوع الجهاز المطلوب", "radio", True, "جهاز مكتبي", "جهاز مكتبي, كمبيوتر محمول (لابتوب), تابلت لوحي, شاشة إضافية", "اختر نوع العتاد الأساسي", "", 1),
                            ("specs", "المواصفات المطلوبة بالتفصيل", "richtext", False, "", "", "أدخل المواصفات المفضلة (الرام، المعالج، المساحة)", "", 2),
                            ("reason", "سبب الطلب والاحتياج", "richtext", True, "", "", "مبرر تقديم طلب جهاز جديد للموظف", "", 3)
                        ]
                    elif rt_name == "طلب قطع غيار":
                        fields = [
                            ("part_name", "اسم القطعة أو أصل الصيانة", "text", True, "", "", "الاسم الفني للقطعة المطلوبة", "", 1),
                            ("quantity", "الكمية المطلوبة", "number", True, "1", "", "الكمية اللازمة لإنجاز الصيانة", "الحد الأقصى للتمرير السريع", 2),
                            ("machine_no", "رقم الآلة / المرفق المتأثر", "text", False, "", "", "كود التعريف الخاص بالآلة أو الغرفة المتضررة", "", 3)
                        ]
                    elif rt_name == "طلب إجازة دورية":
                        fields = [
                            ("leave_type", "نوع الإجازة", "dropdown", True, "سنوية", "سنوية, مرضية, بدون راتب, اضطرارية", "اختر نوع الإجازة", "", 1),
                            ("start_date", "تاريخ بداية الإجازة", "date", True, "", "", "يوم بدء الإجازة الفعلي", "", 2),
                            ("days_count", "عدد أيام الإجازة المطلوبة", "number", True, "5", "", "مدة الإجازة بالأيام", "الرجاء التأكد من رصيدك المتاح", 3)
                        ]
                    else:
                        fields = [
                            ("general_notes", "تفاصيل وتوضيح الطلب", "richtext", True, "", "", "اكتب تفاصيل طلبك هنا لتسهيل المهمة", "", 1)
                        ]
                        
                    for f_name, f_lbl, f_type, req, def_val, opts, ph, help_t, order in fields:
                        fld = FormField(
                            request_type_id=rt.id,
                            name=f_name,
                            label=f_lbl,
                            field_type=f_type,
                            is_required=req,
                            default_value=def_val,
                            options=opts,
                            placeholder=ph,
                            help_text=help_t,
                            field_order=order
                        )
                        db.add(fld)
                    db.flush()

        db.commit()
    except Exception as e:
        print(f"خطأ أثناء بذر البيانات التجريبية ونظام ESM: {e}")
    finally:
        db.close()

# تشغيل البذر تلقائياً
seed_database()

# تهيئة تطبيق FastAPI
app = FastAPI(
    title=settings.PROJECT_NAME,
    description="نظام إدارة طلبات الدعم والخدمات الموحد (ESM Platform)",
    version="2.0.0"
)

# التأكد من وجود مجلد رفع المرفقات على الخادم
os.makedirs(settings.UPLOAD_DIR, exist_ok=True)

# ربط مجلد الرفع ليتم الوصول إليه عبر الويب لعرض الصور والمستندات المرفقة
app.mount("/uploads", StaticFiles(directory=settings.UPLOAD_DIR), name="uploads")

# تضمين مسارات الراوترات المختلفة في التطبيق
app.include_router(auth.router)
app.include_router(tickets.router)
app.include_router(dashboard.router)
app.include_router(reports.router)
app.include_router(notifications.router)
app.include_router(admin.router)

# معالجة الخطأ 401 (غير مسجل) تلقائياً عن طريق توجيه المستخدم لصفحة تسجيل الدخول بدلاً من شاشة خطأ جافة
@app.exception_handler(status.HTTP_401_UNAUTHORIZED)
async def unauthorized_exception_handler(request: Request, exc):
    return RedirectResponse(url="/auth/login", status_code=status.HTTP_303_SEE_OTHER)

# معالجة الخطأ 404 (الصفحة غير موجودة) لتوفير تجربة مستخدم رائعة ومتكاملة
@app.exception_handler(status.HTTP_404_NOT_FOUND)
async def not_found_exception_handler(request: Request, exc):
    return RedirectResponse(url="/")
