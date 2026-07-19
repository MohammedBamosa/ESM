from pydantic import BaseModel
from typing import Optional

# البيانات الأساسية للمستخدم
class UserBase(BaseModel):
    username: str
    full_name: str
    department: str
    role: str
    manager_id: Optional[int] = None

# البيانات المطلوبة عند إنشاء مستخدم جديد
class UserCreate(UserBase):
    password: str

# شكل البيانات التي يتم إرجاعها للمستخدم (Response)
class UserResponse(UserBase):
    id: int

    class Config:
        from_attributes = True  # تتيح لـ Pydantic قراءة البيانات من كائنات SQLAlchemy مباشرة
