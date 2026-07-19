from sqlalchemy.orm import Session
from app.models.ticket import Ticket, Comment, Attachment, TicketStatus, TicketPriority, TicketType
from app.models.user import User, UserRole
from app.models.esm import Service, RequestType, WorkflowStage, AssignmentRule, Workflow
from typing import List, Optional
from datetime import datetime
import json
from app.services.notification_service import NotificationService

class TicketService:
    @staticmethod
    def get_ticket_by_id(db: Session, ticket_id: int) -> Optional[Ticket]:
        """
        جلب تذكرة معينة بواسطة معرفها الرقمي
        """
        return db.query(Ticket).filter(Ticket.id == ticket_id).first()

    @staticmethod
    def get_tickets_for_user(db: Session, user: User) -> List[Ticket]:
        """
        الحصول على التذاكر المتاحة للعرض للموظف بناءً على الصلاحيات والأدوار:
        - الـ Admin: يرى كافة تذاكر المخرجات.
        - الـ IT Support: يرى كل الطلبات باستثناء تلك التي تنتظر الموافقات.
        - الـ Manager: يرى التذاكر الخاصة بقسمه والتي تنتظر موافقته للتصديق.
        - الـ User: يرى تذاكره فقط.
        """
        if user.role == UserRole.ADMIN.value:
            return db.query(Ticket).order_by(Ticket.created_at.desc()).all()
            
        elif user.role == UserRole.IT_SUPPORT.value:
            return db.query(Ticket).filter(
                Ticket.status != TicketStatus.PENDING_APPROVAL.value
            ).order_by(Ticket.created_at.desc()).all()
            
        elif user.role == UserRole.MANAGER.value:
            return db.query(Ticket).join(User, Ticket.user_id == User.id).filter(
                (Ticket.user_id == user.id) | 
                (User.department == user.department) |
                (User.manager_id == user.id)
            ).order_by(Ticket.created_at.desc()).all()
            
        else:
            return db.query(Ticket).filter(Ticket.user_id == user.id).order_by(Ticket.created_at.desc()).all()

    @staticmethod
    def create_ticket(
        db: Session, 
        user_id: int, 
        title: str, 
        description: str, 
        ticket_type: str, 
        priority: str,
        service_id: Optional[int] = None,
        request_type_id: Optional[int] = None,
        custom_fields_data: Optional[dict] = None
    ) -> Ticket:
        """
        إنشاء تذكرة جديدة.
        تحديد الحالات والاعتمادات وسير العمل تلقائياً بناءً على مدخلات الخدمة ونوع الطلب.
        """
        requires_approval = False
        status = TicketStatus.NEW.value
        stage_id = None
        
        # 1. التحقق من إعدادات الـ ESM المتقدمة إذا تم تحديد نوع الطلب من الواجهة
        if request_type_id:
            rt = db.query(RequestType).filter(RequestType.id == request_type_id).first()
            if rt:
                requires_approval = rt.approval_required
                status = TicketStatus.PENDING_APPROVAL.value if requires_approval else TicketStatus.NEW.value
                
                # جلب سير العمل المرتبط لتحديد المرحلة الابتدائية
                if rt.workflow_id:
                    status_seek = "Pending_Approval" if requires_approval else "New"
                    stage = db.query(WorkflowStage).filter(
                        WorkflowStage.workflow_id == rt.workflow_id,
                        WorkflowStage.status_value == status_seek
                    ).first()
                    if not stage:
                        stage = db.query(WorkflowStage).filter(
                            WorkflowStage.workflow_id == rt.workflow_id
                        ).order_by(WorkflowStage.stage_order.asc()).first()
                    
                    if stage:
                        stage_id = stage.id
        else:
            # التوافقية القديمة
            approval_required_types = [
                TicketType.ADD_ERP_USER.value,
                TicketType.EDIT_ERP_USER.value,
                TicketType.GRANT_PERMISSION.value,
                TicketType.DELETE_DATA.value
            ]
            requires_approval = ticket_type in approval_required_types
            status = TicketStatus.PENDING_APPROVAL.value if requires_approval else TicketStatus.NEW.value

        # تحويل الحقول المخصصة لنص JSON لتخزينها
        custom_fields_str = json.dumps(custom_fields_data) if custom_fields_data else None

        db_ticket = Ticket(
            title=title,
            description=description,
            ticket_type=ticket_type,
            priority=priority,
            status=status,
            requires_approval=requires_approval,
            user_id=user_id,
            service_id=service_id,
            request_type_id=request_type_id,
            current_stage_id=stage_id,
            custom_fields_data=custom_fields_str
        )
        db.add(db_ticket)
        db.flush()  # للحصول على معرف التذكرة

        # 2. محرك التعيين الديناميكي (Dynamic Assignment Engine)
        assigned_to_id = None
        user_obj = db.query(User).filter(User.id == user_id).first()
        dept = user_obj.department if user_obj else None
        
        # البحث عن قاعدة تعيين مطابقة بالترتيب التنازلي للتخصيص
        rule = db.query(AssignmentRule).filter(
            AssignmentRule.request_type_id == request_type_id,
            AssignmentRule.department == dept,
            AssignmentRule.priority == priority
        ).first()
        
        if not rule:
            rule = db.query(AssignmentRule).filter(
                AssignmentRule.request_type_id == request_type_id,
                AssignmentRule.priority == priority
            ).first()
            
        if not rule:
            rule = db.query(AssignmentRule).filter(
                AssignmentRule.service_id == service_id,
                AssignmentRule.department == dept
            ).first()
            
        if not rule:
            rule = db.query(AssignmentRule).filter(
                AssignmentRule.request_type_id == request_type_id
            ).first()
            
        if not rule:
            rule = db.query(AssignmentRule).filter(
                AssignmentRule.service_id == service_id
            ).first()

        if rule:
            db_ticket.assigned_to_id = rule.assigned_to_id
            # إذا تم تعيين المهندس مباشرة، نقوم بتحديث مرحلة العمل إن أمكن
            if not requires_approval:
                db_ticket.status = TicketStatus.IN_PROGRESS.value
                if request_type_id:
                    rt = db.query(RequestType).filter(RequestType.id == request_type_id).first()
                    if rt and rt.workflow_id:
                        stage = db.query(WorkflowStage).filter(
                            WorkflowStage.workflow_id == rt.workflow_id,
                            WorkflowStage.status_value == "Assigned"
                        ).first()
                        if stage:
                            db_ticket.current_stage_id = stage.id

        db.commit()
        db.refresh(db_ticket)
        NotificationService.notify_ticket_created(db, db_ticket)
        return db_ticket

    @staticmethod
    def approve_ticket(db: Session, ticket_id: int, manager_id: int) -> bool:
        """
        اعتماد وموافقة المدير على التذكرة لتنتقل مباشرة لقسم الدعم الفني وتصبح بحالة 'جديد'
        """
        ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()
        if not ticket or ticket.status != TicketStatus.PENDING_APPROVAL.value:
            return False
            
        ticket.status = TicketStatus.NEW.value
        ticket.updated_at = datetime.utcnow()
        
        # تحديث مرحلة سير العمل في حال وجود الـ ESM
        if ticket.request_type_id:
            rt = db.query(RequestType).filter(RequestType.id == ticket.request_type_id).first()
            if rt and rt.workflow_id:
                stage = db.query(WorkflowStage).filter(
                    WorkflowStage.workflow_id == rt.workflow_id,
                    WorkflowStage.status_value == "New"
                ).first()
                if stage:
                    ticket.current_stage_id = stage.id
        
        comment = Comment(
            ticket_id=ticket.id,
            user_id=manager_id,
            content="✓ تم اعتماد الطلب من قبل المسؤول المباشر بنجاح وتحويل التذكرة تلقائياً للبدء بالتنفيذ."
        )
        db.add(comment)
        db.commit()
        
        manager = db.query(User).filter(User.id == manager_id).first()
        manager_name = manager.full_name if manager else "المدير المباشر"
        NotificationService.notify_ticket_approved(db, ticket, manager_name)
        return True

    @staticmethod
    def reject_ticket(db: Session, ticket_id: int, manager_id: int) -> bool:
        """
        رفض طلب التذكرة من قبل المدير لتصبح التذكرة مرفوضة ومنتهية
        """
        ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()
        if not ticket or ticket.status != TicketStatus.PENDING_APPROVAL.value:
            return False
            
        ticket.status = TicketStatus.REJECTED.value
        ticket.updated_at = datetime.utcnow()
        
        comment = Comment(
            ticket_id=ticket.id,
            user_id=manager_id,
            content="✗ تم رفض الطلب من قبل المسؤول المباشر وإلغاء المعاملة."
        )
        db.add(comment)
        db.commit()
        
        manager = db.query(User).filter(User.id == manager_id).first()
        manager_name = manager.full_name if manager else "المدير المباشر"
        NotificationService.notify_ticket_rejected(db, ticket, manager_name)
        return True

    @staticmethod
    def update_ticket_status(db: Session, ticket_id: int, new_status: str, stage_id: Optional[int] = None) -> bool:
        """
        تحديث حالة التذكرة ومرحلة سير العمل
        """
        ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()
        if not ticket:
            return False
            
        old_status = ticket.status
        ticket.status = new_status
        if stage_id:
            ticket.current_stage_id = stage_id
            
        ticket.updated_at = datetime.utcnow()
        db.commit()
        
        NotificationService.notify_ticket_status_changed(db, ticket, old_status, new_status)
        return True

    @staticmethod
    def add_comment(db: Session, ticket_id: int, user_id: int, content: str) -> Comment:
        """
        إضافة تعليق جديد إلى التذكرة
        """
        comment = Comment(
            ticket_id=ticket_id,
            user_id=user_id,
            content=content
        )
        db.add(comment)
        
        ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()
        if ticket:
            ticket.updated_at = datetime.utcnow()
            
        db.commit()
        db.refresh(comment)
        NotificationService.notify_comment_added(db, comment)
        return comment

    @staticmethod
    def add_attachment(db: Session, ticket_id: int, file_path: str, file_name: str, file_type: str) -> Attachment:
        """
        ربط ملف مرفق جديد بالتذكرة
        """
        attachment = Attachment(
            ticket_id=ticket_id,
            file_path=file_path,
            file_name=file_name,
            file_type=file_type
        )
        db.add(attachment)
        db.commit()
        db.refresh(attachment)
        return attachment
