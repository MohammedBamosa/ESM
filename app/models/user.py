import enum
from sqlalchemy import Column, Integer, String, ForeignKey, Boolean
from sqlalchemy.orm import relationship
from app.core.database import Base

# تعريف الأدوار المتاحة للمستخدمين في النظام
class UserRole(str, enum.Enum):
    USER = "User"
    IT_SUPPORT = "IT Support"
    MANAGER = "Manager"
    ADMIN = "Admin"

class User(Base):
    __tablename__ = "users"
    
    id = Column(Integer, primary_key=True, index=True)
    username = Column(String, unique=True, index=True, nullable=False)
    hashed_password = Column(String, nullable=False)
    full_name = Column(String, nullable=False)
    department = Column(String, nullable=False)
    role = Column(String, default=UserRole.USER.value, nullable=False)  # الصلاحية
    manager_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    
    # العلاقات (Relationships)
    manager = relationship("User", remote_side=[id], back_populates="subordinates")
    subordinates = relationship("User", back_populates="manager")
    
    # تتيح لنا استدعاء التذاكر أو التعليقات الخاصة بالمستخدم بسهولة عبر الكود
    tickets = relationship("Ticket", back_populates="creator", cascade="all, delete-orphan", foreign_keys="[Ticket.user_id]")
    comments = relationship("Comment", back_populates="user", cascade="all, delete-orphan")
