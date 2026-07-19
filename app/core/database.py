from sqlalchemy import create_engine
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
from app.core.config import settings

# تحديد معاملات الاتصال الخاصة بـ SQLite (لتفادي مشاكل الخيوط المتعددة في SQLite)
connect_args = {}
if settings.DATABASE_URL.startswith("sqlite"):
    connect_args = {"check_same_thread": False}

# إنشاء محرك الاتصال بقاعدة البيانات (Database Engine)
engine = create_engine(settings.DATABASE_URL, connect_args=connect_args)

# إنشاء مصنع الجلسات (Session Factory) للتعامل مع العمليات
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# الفئة الأساسية (Base Class) التي ترث منها جميع جداول قاعدة البيانات (Models)
Base = declarative_base()

# دالة مساعدة (Dependency) لفتح وإغلاق جلسة قاعدة البيانات تلقائياً مع كل طلب (Request)
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
