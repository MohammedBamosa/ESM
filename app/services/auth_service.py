from sqlalchemy.orm import Session
from app.models.user import User
from app.auth.hashing import Hasher
from app.schemas.user import UserCreate
from typing import Optional

class AuthService:
    @staticmethod
    def authenticate_user(db: Session, username: str, password: str) -> Optional[User]:
        """
        التحقق من بيانات اعتماد المستخدم لتسجيل الدخول
        """
        user = db.query(User).filter(User.username == username).first()
        if not user:
            return None
        if not Hasher.verify_password(password, user.hashed_password):
            return None
        return user

    @staticmethod
    def create_user(db: Session, user_in: UserCreate) -> User:
        """
        إنشاء مستخدم جديد في النظام بعد التحقق من عدم تكرار اسم المستخدم وتشفير كلمة مروره
        """
        existing_user = db.query(User).filter(User.username == user_in.username).first()
        if existing_user:
            raise ValueError("اسم المستخدم هذا مسجل بالفعل")
            
        hashed_password = Hasher.get_password_hash(user_in.password)
        db_user = User(
            username=user_in.username,
            hashed_password=hashed_password,
            full_name=user_in.full_name,
            department=user_in.department,
            role=user_in.role,
            manager_id=user_in.manager_id
        )
        db.add(db_user)
        db.commit()
        db.refresh(db_user)
        return db_user

    @staticmethod
    def change_password(db: Session, user_id: int, new_password: str) -> bool:
        """
        تغيير كلمة المرور للمستخدم
        """
        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            return False
        user.hashed_password = Hasher.get_password_hash(new_password)
        db.commit()
        return True
