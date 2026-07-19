import os
from dotenv import load_dotenv

# تحميل متغيرات البيئة من ملف .env
load_dotenv()

class Settings:
    PROJECT_NAME: str = "IT Help Desk"
    
    # مفتاح الأمان لتشفير الـ JWT والجلسات
    SECRET_KEY: str = os.getenv("SECRET_KEY", "super_secret_key_it_helpdesk_2026")
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440  # 24 ساعة
    
    # مسار قاعدة البيانات SQLite بشكل افتراضي
    # يمكن تغييره مستقبلاً في ملف .env ليكون PostgreSQL
    DATABASE_URL: str = os.getenv("DATABASE_URL", "sqlite:///./it_helpdesk.db")
    
    # مجلد رفع المرفقات
    UPLOAD_DIR: str = os.getenv("UPLOAD_DIR", "./uploads")

settings = Settings()
