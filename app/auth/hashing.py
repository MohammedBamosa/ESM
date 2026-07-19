import bcrypt

class Hasher:
    @staticmethod
    def verify_password(plain_password: str, hashed_password: str) -> bool:
        """
        التحقق من تطابق كلمة المرور المدخلة مع كلمة المرور المشفرة باستخدام bcrypt مباشرة
        بدون الاعتماد على مكتبة passlib لتفادي مشاكل التوافقية مع الإصدارات الحديثة
        """
        try:
            pwd_bytes = plain_password.encode('utf-8')
            hashed_bytes = hashed_password.encode('utf-8')
            return bcrypt.checkpw(pwd_bytes, hashed_bytes)
        except Exception as e:
            print(f"Error verifying password: {e}")
            return False

    @staticmethod
    def get_password_hash(password: str) -> str:
        """
        تشفير كلمة المرور بشكل آمن باستخدام bcrypt مباشرة قبل حفظها في قاعدة البيانات
        """
        pwd_bytes = password.encode('utf-8')
        salt = bcrypt.gensalt()
        hashed = bcrypt.hashpw(pwd_bytes, salt)
        return hashed.decode('utf-8')
