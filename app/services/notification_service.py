import json
from datetime import datetime
from typing import Dict, List, Optional
from fastapi import WebSocket
from sqlalchemy.orm import Session
from sqlalchemy import desc

from app.models.notification import Notification, NotificationSettings, NotificationType
from app.models.user import User, UserRole

class ConnectionManager:
    """
    مدير اتصالات الـ WebSocket للربط الفوري مع المستخدمين النشطين
    """
    def __init__(self):
        # قاموس يربط معرف المستخدم (user_id) بقائمة من اتصالات WebSocket المفتوحة له
        self.active_connections: Dict[int, List[WebSocket]] = {}

    async def connect(self, user_id: int, websocket: WebSocket):
        await websocket.accept()
        if user_id not in self.active_connections:
            self.active_connections[user_id] = []
        self.active_connections[user_id].append(websocket)

    def disconnect(self, user_id: int, websocket: WebSocket):
        if user_id in self.active_connections:
            if websocket in self.active_connections[user_id]:
                self.active_connections[user_id].remove(websocket)
            if not self.active_connections[user_id]:
                del self.active_connections[user_id]

    async def send_personal_message(self, message: dict, user_id: int):
        if user_id in self.active_connections:
            for connection in self.active_connections[user_id]:
                try:
                    await connection.send_json(message)
                except Exception:
                    # في حال انقطع الاتصال بشكل غير متوقع
                    pass

# مثيل عام لمدير الاتصال
manager = ConnectionManager()

class NotificationService:
    @staticmethod
    def get_or_create_settings(db: Session, user_id: int) -> NotificationSettings:
        """
        جلب إعدادات الإشعارات للمستخدم، وإذا لم تكن موجودة يتم إنشاؤها بالقيم الافتراضية
        """
        settings = db.query(NotificationSettings).filter(NotificationSettings.user_id == user_id).first()
        if not settings:
            settings = NotificationSettings(
                user_id=user_id,
                browser_notifications=True,
                in_app_notifications=True,
                sound_notifications=True,
                email_notifications=False,
                sms_notifications=False,
                whatsapp_notifications=False
            )
            db.add(settings)
            db.commit()
            db.refresh(settings)
        return settings

    @staticmethod
    def update_settings(db: Session, user_id: int, browser: bool, in_app: bool, sound: bool) -> NotificationSettings:
        """
        تحديث إعدادات التنبيهات الخاصة بالمستخدم
        """
        settings = NotificationService.get_or_create_settings(db, user_id)
        settings.browser_notifications = browser
        settings.in_app_notifications = in_app
        settings.sound_notifications = sound
        db.commit()
        db.refresh(settings)
        return settings

    @staticmethod
    async def create_notification(
        db: Session,
        user_id: int,
        title: str,
        message: str,
        notification_type: NotificationType,
        related_ticket_id: Optional[int] = None
    ) -> Optional[Notification]:
        """
        إنشاء إشعار جديد وحفظه في قاعدة البيانات، وإرساله فوراً عبر WebSocket إذا كان المستخدم متصلاً
        """
        # جلب إعدادات المستخدم والتحقق منها
        user_settings = NotificationService.get_or_create_settings(db, user_id)
        
        # إذا كان المستخدم قد ألغى كلاً من التنبيهات داخل التطبيق وفي المتصفح، فلن ننشئ إشعاراً
        if not user_settings.in_app_notifications and not user_settings.browser_notifications:
            return None

        # إنشاء الإشعار في قاعدة البيانات
        db_notification = Notification(
            user_id=user_id,
            title=title,
            message=message,
            notification_type=notification_type.value,
            related_ticket_id=related_ticket_id,
            is_read=False
        )
        db.add(db_notification)
        db.commit()
        db.refresh(db_notification)

        # تحضير حمولة البيانات للإرسال الفوري
        payload = {
            "id": db_notification.id,
            "title": db_notification.title,
            "message": db_notification.message,
            "notification_type": db_notification.notification_type,
            "related_ticket_id": db_notification.related_ticket_id,
            "is_read": db_notification.is_read,
            "created_at": db_notification.created_at.strftime("%Y-%m-%d %H:%M:%S"),
            "settings": {
                "browser_notifications": user_settings.browser_notifications,
                "sound_notifications": user_settings.sound_notifications,
                "in_app_notifications": user_settings.in_app_notifications
            }
        }

        # إرسال عبر الـ WebSocket في الخلفية بشكل فوري
        await manager.send_personal_message(payload, user_id)
        
        return db_notification

    @staticmethod
    def send_notification_sync(
        db: Session,
        user_id: int,
        title: str,
        message: str,
        notification_type: NotificationType,
        related_ticket_id: Optional[int] = None
    ):
        """
        طريقة متزامنة آمنة لإنشاء إرسال إشعار في الخلفية دون تعطيل عمل الخادم
        """
        import asyncio
        coro = NotificationService.create_notification(
            db=db,
            user_id=user_id,
            title=title,
            message=message,
            notification_type=notification_type,
            related_ticket_id=related_ticket_id
        )
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                loop.create_task(coro)
            else:
                loop.run_until_complete(coro)
        except RuntimeError:
            asyncio.run(coro)

    @staticmethod
    def get_unread_count(db: Session, user_id: int) -> int:
        """
        الحصول على عدد الإشعارات غير المقروءة للمستخدم
        """
        return db.query(Notification).filter(
            Notification.user_id == user_id,
            Notification.is_read == False
        ).count()

    @staticmethod
    def get_recent_notifications(db: Session, user_id: int, limit: int = 10) -> List[Notification]:
        """
        جلب الإشعارات الأخيرة للمستخدم (سواء المقروءة أو غير المقروءة)
        """
        return db.query(Notification).filter(
            Notification.user_id == user_id
        ).order_by(desc(Notification.created_at)).limit(limit).all()

    @staticmethod
    def get_all_notifications(db: Session, user_id: int) -> List[Notification]:
        """
        جلب كافة إشعارات المستخدم مرتبة من الأحدث للأقدم
        """
        return db.query(Notification).filter(
            Notification.user_id == user_id
        ).order_by(desc(Notification.created_at)).all()

    @staticmethod
    def mark_as_read(db: Session, user_id: int, notification_id: int) -> bool:
        """
        تحديد إشعار معين كـ مقروء
        """
        notification = db.query(Notification).filter(
            Notification.id == notification_id,
            Notification.user_id == user_id
        ).first()
        
        if not notification:
            return False
            
        if not notification.is_read:
            notification.is_read = True
            notification.read_at = datetime.utcnow()
            db.commit()
            
        return True

    @staticmethod
    def mark_all_as_read(db: Session, user_id: int) -> int:
        """
        تحديد كافة إشعارات المستخدم كـ مقروءة
        """
        unread_notifications = db.query(Notification).filter(
            Notification.user_id == user_id,
            Notification.is_read == False
        ).all()
        
        count = len(unread_notifications)
        for notification in unread_notifications:
            notification.is_read = True
            notification.read_at = datetime.utcnow()
            
        if count > 0:
            db.commit()
            
        return count

    @staticmethod
    def notify_ticket_created(db: Session, ticket):
        """
        عند إنشاء تذكرة جديدة:
        1. تنبيه منشئ التذكرة بنجاح العملية (Success)
        2. إذا كانت تحتاج موافقة المدير: تنبيه المدير المباشر (Approval)
        3. إذا كانت لا تحتاج موافقة: تنبيه كافة موظفي الدعم الفني والآدمن (Assignment)
        """
        # 1. تنبيه منشئ التذكرة
        NotificationService.send_notification_sync(
            db=db,
            user_id=ticket.user_id,
            title="تم إنشاء التذكرة بنجاح",
            message=f"تم تسجيل تذكرتك رقم #{ticket.id} ({ticket.title}) بنجاح وهي قيد المتابعة.",
            notification_type=NotificationType.SUCCESS,
            related_ticket_id=ticket.id
        )
        
        # 2. التحقق من حاجة التذكرة لموافقة المدير
        if ticket.requires_approval:
            creator = ticket.creator
            if creator and creator.manager_id:
                NotificationService.send_notification_sync(
                    db=db,
                    user_id=creator.manager_id,
                    title="موافقة المدير مطلوبة",
                    message=f"يتطلب طلب الموظف {creator.full_name} ({ticket.title}) موافقتك المباشرة للاعتماد.",
                    notification_type=NotificationType.APPROVAL,
                    related_ticket_id=ticket.id
                )
        else:
            # 3. تنبيه الدعم الفني والآدمن
            support_users = db.query(User).filter(User.role.in_([UserRole.IT_SUPPORT.value, UserRole.ADMIN.value])).all()
            for s_user in support_users:
                # لا نرسل لمنشئ التذكرة نفسه إذا كان جزءاً من الدعم الفني
                if s_user.id != ticket.user_id:
                    NotificationService.send_notification_sync(
                        db=db,
                        user_id=s_user.id,
                        title="تذكرة جديدة للمتابعة",
                        message=f"تم إنشاء تذكرة جديدة رقم #{ticket.id} ({ticket.title}) وبانتظار التعيين لموظف الدعم.",
                        notification_type=NotificationType.INFORMATION,
                        related_ticket_id=ticket.id
                    )

    @staticmethod
    def notify_ticket_assigned(db: Session, ticket):
        """
        عند تعيين تذكرة لموظف دعم فني:
        1. تنبيه منشئ التذكرة باسم الموظف المسؤول (Information)
        2. تنبيه موظف الدعم الفني بالتعيين الجديد (Assignment)
        """
        if ticket.assigned_to_id:
            technician = ticket.assigned_to
            tech_name = technician.full_name if technician else "فني الدعم"
            # تنبيه المنشئ
            NotificationService.send_notification_sync(
                db=db,
                user_id=ticket.user_id,
                title="تم تعيين مهندس الدعم",
                message=f"تم إسناد تذكرتك رقم #{ticket.id} للمهندس {tech_name} للبدء في معالجتها.",
                notification_type=NotificationType.INFORMATION,
                related_ticket_id=ticket.id
            )
            # تنبيه الفني
            NotificationService.send_notification_sync(
                db=db,
                user_id=ticket.assigned_to_id,
                title="تذكرة جديدة مسندة إليك",
                message=f"تم إسناد تذكرة جديدة رقم #{ticket.id} ({ticket.title}) إليك لمباشرة العمل.",
                notification_type=NotificationType.ASSIGNMENT,
                related_ticket_id=ticket.id
            )

    @staticmethod
    def notify_ticket_approved(db: Session, ticket, manager_name: str):
        """
        عند موافقة المدير على تذكرة:
        1. تنبيه منشئ التذكرة (Success)
        2. تنبيه موظفي الدعم والآدمن (Information)
        """
        NotificationService.send_notification_sync(
            db=db,
            user_id=ticket.user_id,
            title="تم اعتماد طلبك",
            message=f"وافق المدير {manager_name} على طلبك رقم #{ticket.id} وتم تحويله لقسم الدعم الفني.",
            notification_type=NotificationType.SUCCESS,
            related_ticket_id=ticket.id
        )
        
        # تنبيه الدعم والآدمن
        support_users = db.query(User).filter(User.role.in_([UserRole.IT_SUPPORT.value, UserRole.ADMIN.value])).all()
        for s_user in support_users:
            if s_user.id != ticket.user_id:
                NotificationService.send_notification_sync(
                    db=db,
                    user_id=s_user.id,
                    title="تذكرة معتمدة جديدة",
                    message=f"تم اعتماد تذكرة رقم #{ticket.id} من المدير وهي جاهزة للمتابعة والتعيين.",
                    notification_type=NotificationType.INFORMATION,
                    related_ticket_id=ticket.id
                )

    @staticmethod
    def notify_ticket_rejected(db: Session, ticket, manager_name: str):
        """
        عند رفض المدير لتذكرة:
        1. تنبيه منشئ التذكرة (Warning)
        """
        NotificationService.send_notification_sync(
            db=db,
            user_id=ticket.user_id,
            title="تم رفض طلبك",
            message=f"تم رفض طلبك رقم #{ticket.id} ({ticket.title}) من قبل المدير المباشر {manager_name}.",
            notification_type=NotificationType.WARNING,
            related_ticket_id=ticket.id
        )

    @staticmethod
    def notify_ticket_status_changed(db: Session, ticket, old_status: str, new_status: str):
        """
        عند تغيير حالة التذكرة:
        1. تنبيه منشئ التذكرة بالحالة الجديدة (Information / Success / Warning)
        2. إذا تم إغلاق التذكرة أو إعادة فتحها (Success / Warning)
        3. تنبيه الفني المتابع للتذكرة إذا كان من غير فئته
        """
        # تحديد فئة التنبيه بناءً على الحالة
        notif_type = NotificationType.INFORMATION
        title = "تحديث حالة التذكرة"
        msg = f"تم تغيير حالة تذكرتك رقم #{ticket.id} من ({old_status}) إلى ({new_status})."
        
        if new_status == "مغلق" or new_status == "closed" or new_status == "مغلقة":
            notif_type = NotificationType.SUCCESS
            title = "تم إغلاق التذكرة"
            msg = f"تم إغلاق تذكرتك رقم #{ticket.id} ({ticket.title}) بشكل نهائي."
        elif (new_status == "جديد" or new_status == "new") and (old_status == "مغلق" or old_status == "closed"):
            notif_type = NotificationType.WARNING
            title = "إعادة فتح التذكرة"
            msg = f"تم إعادة فتح تذكرتك رقم #{ticket.id} وبانتظار الدعم الفني."

        # تنبيه المنشئ
        NotificationService.send_notification_sync(
            db=db,
            user_id=ticket.user_id,
            title=title,
            message=msg,
            notification_type=notif_type,
            related_ticket_id=ticket.id
        )
        
        # تنبيه الفني المعين للتذكرة (إذا وجد وكان المغير شخصاً آخر)
        if ticket.assigned_to_id and ticket.assigned_to_id != ticket.user_id:
            NotificationService.send_notification_sync(
                db=db,
                user_id=ticket.assigned_to_id,
                title=f"تغيير في حالة تذكرة مسندة",
                message=f"تم تعديل حالة التذكرة #{ticket.id} المسندة إليك إلى ({new_status}).",
                notification_type=NotificationType.INFORMATION,
                related_ticket_id=ticket.id
            )

    @staticmethod
    def notify_comment_added(db: Session, comment):
        """
        عند إضافة تعليق جديد:
        1. إذا كان المعلق هو المنشئ: تنبيه الفني المسؤول (إذا كان موجوداً) أو الدعم الفني كله
        2. إذا كان المعلق شخصاً آخر: تنبيه منشئ التذكرة (Information)
        3. تنبيه الفني المسؤول إذا كان المعلق ليس هو الفني
        """
        ticket = comment.ticket
        if not ticket:
            return
            
        commenter = comment.user
        commenter_name = commenter.full_name if commenter else "مستخدم"
        
        # إذا كان المعلق هو صاحب التذكرة نفسه
        if comment.user_id == ticket.user_id:
            if ticket.assigned_to_id:
                # تنبيه المهندس المسؤول
                NotificationService.send_notification_sync(
                    db=db,
                    user_id=ticket.assigned_to_id,
                    title="تعليق جديد من صاحب الطلب",
                    message=f"أضاف صاحب الطلب تعليقاً جديداً على التذكرة #{ticket.id}: \"{comment.content[:40]}...\"",
                    notification_type=NotificationType.INFORMATION,
                    related_ticket_id=ticket.id
                )
            else:
                # تنبيه كافة موظفي الدعم والمسؤولين
                support_users = db.query(User).filter(User.role.in_([UserRole.IT_SUPPORT.value, UserRole.ADMIN.value])).all()
                for s_user in support_users:
                    if s_user.id != comment.user_id:
                        NotificationService.send_notification_sync(
                            db=db,
                            user_id=s_user.id,
                            title="تعليق جديد على تذكرة غير مسندة",
                            message=f"أضاف الموظف تعليقاً على التذكرة غير المسندة #{ticket.id}: \"{comment.content[:40]}...\"",
                            notification_type=NotificationType.INFORMATION,
                            related_ticket_id=ticket.id
                        )
        else:
            # إذا كان المعلق شخصاً آخر غير صاحب التذكرة (تنبيه صاحب التذكرة)
            NotificationService.send_notification_sync(
                db=db,
                user_id=ticket.user_id,
                title="تعليق جديد على تذكرتك",
                message=f"أضاف {commenter_name} تعليقاً جديداً على تذكرتك #{ticket.id}: \"{comment.content[:40]}...\"",
                notification_type=NotificationType.INFORMATION,
                related_ticket_id=ticket.id
            )
            
            # تنبيه المهندس المسؤول إذا لم يكن هو كاتب التعليق
            if ticket.assigned_to_id and comment.user_id != ticket.assigned_to_id:
                NotificationService.send_notification_sync(
                    db=db,
                    user_id=ticket.assigned_to_id,
                    title="تعليق جديد على تذكرة تتابعها",
                    message=f"أضاف {commenter_name} تعليقاً على التذكرة #{ticket.id} التي تتابعها.",
                    notification_type=NotificationType.INFORMATION,
                    related_ticket_id=ticket.id
                )

    @staticmethod
    def notify_user_created(db: Session, target_user):
        """
        عند إنشاء مستخدم جديد من قبل المسؤول:
        1. تنبيه المستخدم الجديد بإنشاء الحساب والترحيب به
        """
        NotificationService.send_notification_sync(
            db=db,
            user_id=target_user.id,
            title="مرحباً بك في نظام الدعم الفني",
            message=f"أهلاً بك {target_user.full_name}! لقد قام مسؤول النظام بإنشاء حسابك بنجاح.",
            notification_type=NotificationType.SUCCESS
        )

    @staticmethod
    def notify_password_reset(db: Session, target_user):
        """
        عند إعادة تعيين كلمة مرور المستخدم
        1. تنبيه المستخدم بإعادة التعيين لغرض الأمان
        """
        NotificationService.send_notification_sync(
            db=db,
            user_id=target_user.id,
            title="تنبيه أمان: تغيير كلمة المرور",
            message="تم تحديث كلمة المرور الخاصة بحسابك بنجاح. إذا لم تقم بهذا الإجراء بنفسك، يرجى مراجعة المسؤول فوراً.",
            notification_type=NotificationType.WARNING
        )

    @staticmethod
    def delete_notification(db: Session, user_id: int, notification_id: int) -> bool:
        """
        حذف إشعار معين للمستخدم بشكل نهائي
        """
        notification = db.query(Notification).filter(
            Notification.id == notification_id,
            Notification.user_id == user_id
        ).first()
        
        if not notification:
            return False
            
        db.delete(notification)
        db.commit()
        return True

    @staticmethod
    def delete_all_notifications(db: Session, user_id: int) -> int:
        """
        حذف كافة إشعارات المستخدم بشكل نهائي
        """
        notifications = db.query(Notification).filter(
            Notification.user_id == user_id
        ).all()
        
        count = len(notifications)
        for notification in notifications:
            db.delete(notification)
            
        if count > 0:
            db.commit()
            
        return count
