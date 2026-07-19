import enum
from sqlalchemy import Column, Integer, String, Boolean, DateTime, ForeignKey, func
from sqlalchemy.orm import relationship
from app.core.database import Base

# مستويات الأولوية للتذكرة
class TicketPriority(str, enum.Enum):
    LOW = "منخفض"
    MEDIUM = "متوسط"
    HIGH = "عالي"

# حالات التذكرة المختلفة
class TicketStatus(str, enum.Enum):
    NEW = "جديد"
    PENDING_APPROVAL = "قيد الموافقة"
    IN_PROGRESS = "قيد التنفيذ"
    COMPLETED = "مكتمل"
    CLOSED = "مغلق"
    REJECTED = "مرفوض من المدير"

# أنواع الطلبات المتاحة
class TicketType(str, enum.Enum):
    # طلبات عادية (لا تحتاج لموافقة المدير)
    HW_MAINTENANCE = "صيانة جهاز"
    PRINTER_MAINTENANCE = "صيانة طابعة"
    SW_MAINTENANCE = "صيانة برنامج"
    NEW_DEVICE = "طلب جهاز جديد"
    
    # طلبات حساسة (تحتاج لموافقة المدير أولاً)
    ADD_ERP_USER = "إضافة مستخدم ERP"
    EDIT_ERP_USER = "تعديل بيانات ERP"
    GRANT_PERMISSION = "فتح صلاحية"
    DELETE_DATA = "حذف بيانات"

class Ticket(Base):
    __tablename__ = "tickets"
    
    id = Column(Integer, primary_key=True, index=True)
    title = Column(String, nullable=False)
    description = Column(String, nullable=False)
    ticket_type = Column(String, nullable=False)
    priority = Column(String, default=TicketPriority.LOW.value, nullable=False)
    status = Column(String, default=TicketStatus.NEW.value, nullable=False)
    requires_approval = Column(Boolean, default=False, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    assigned_to_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=func.now(), nullable=False)
    updated_at = Column(DateTime, default=func.now(), onupdate=func.now(), nullable=False)
    
    # حقول نظام ESM المرن
    service_id = Column(Integer, ForeignKey("services.id"), nullable=True)
    request_type_id = Column(Integer, ForeignKey("request_types.id"), nullable=True)
    current_stage_id = Column(Integer, ForeignKey("workflow_stages.id"), nullable=True)
    custom_fields_data = Column(String, nullable=True)  # تخزين إجابات الحقول الديناميكية بصيغة JSON
    
    # العلاقات (Relationships)
    creator = relationship("User", back_populates="tickets", foreign_keys=[user_id])
    assigned_to = relationship("User", foreign_keys=[assigned_to_id])
    comments = relationship("Comment", back_populates="ticket", cascade="all, delete-orphan", order_by="Comment.created_at.asc()")
    attachments = relationship("Attachment", back_populates="ticket", cascade="all, delete-orphan")
    
    service = relationship("Service", back_populates="tickets", foreign_keys=[service_id])
    request_type = relationship("RequestType", back_populates="tickets", foreign_keys=[request_type_id])
    current_stage = relationship("WorkflowStage", back_populates="tickets", foreign_keys=[current_stage_id])

class Comment(Base):
    __tablename__ = "comments"
    
    id = Column(Integer, primary_key=True, index=True)
    ticket_id = Column(Integer, ForeignKey("tickets.id"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    content = Column(String, nullable=False)
    created_at = Column(DateTime, default=func.now(), nullable=False)
    
    # العلاقات (Relationships)
    ticket = relationship("Ticket", back_populates="comments")
    user = relationship("User", back_populates="comments")

class Attachment(Base):
    __tablename__ = "attachments"
    
    id = Column(Integer, primary_key=True, index=True)
    ticket_id = Column(Integer, ForeignKey("tickets.id"), nullable=False)
    file_path = Column(String, nullable=False)
    file_name = Column(String, nullable=False)
    file_type = Column(String, nullable=False)
    created_at = Column(DateTime, default=func.now(), nullable=False)
    
    # العلاقات (Relationships)
    ticket = relationship("Ticket", back_populates="attachments")
