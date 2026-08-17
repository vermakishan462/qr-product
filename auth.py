import hmac
import hashlib
import secrets
from fastapi import Request, Depends, HTTPException
from sqlalchemy.orm import Session
from database import get_db
import models

SECRET_KEY = "qr-catalog-secret-key-change-me"

class NeedLoginException(Exception):
    pass

def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    key = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt.encode('utf-8'), 100000)
    return f"{salt}:{key.hex()}"

def verify_password(password: str, hashed: str) -> bool:
    try:
        salt, key_hex = hashed.split(":")
        new_key = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt.encode('utf-8'), 100000)
        return hmac.compare_digest(new_key.hex(), key_hex)
    except Exception:
        return False

def sign_session(username: str) -> str:
    signature = hmac.new(SECRET_KEY.encode('utf-8'), username.encode('utf-8'), hashlib.sha256).hexdigest()
    return f"{username}:{signature}"

def verify_session(session_str: str) -> str | None:
    try:
        username, signature = session_str.split(":", 1)
        expected_signature = hmac.new(SECRET_KEY.encode('utf-8'), username.encode('utf-8'), hashlib.sha256).hexdigest()
        if hmac.compare_digest(signature, expected_signature):
            return username
    except Exception:
        pass
    return None

def get_current_admin(request: Request, db: Session = Depends(get_db)) -> models.AdminUser:
    session_cookie = request.cookies.get("admin_session")
    if not session_cookie:
        raise NeedLoginException()
    
    username = verify_session(session_cookie)
    if not username:
        raise NeedLoginException()
        
    admin = db.query(models.AdminUser).filter(models.AdminUser.username == username).first()
    if not admin:
        raise NeedLoginException()
        
    return admin
