from datetime import datetime
from typing import Optional, Dict, Any, Union, TypeVar
from sqlalchemy import Column, Integer, String, DateTime, Float, Boolean, ForeignKey, UniqueConstraint
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import relationship
from sqlalchemy.sql.type_api import TypeEngine
import bcrypt
from pydantic import BaseModel, EmailStr, Field, validator

T = TypeVar("T")

Base = declarative_base()

class ModelMixin:
    """Mixin class for SQLAlchemy models with helper methods."""
    
    def get_id(self) -> int:
        """Get the ID value."""
        value = getattr(self, 'id')
        if value is None:
            raise ValueError("ID cannot be None")
        return int(value)
    
    def get_str(self, attr: str) -> str:
        """Get a string value."""
        value = getattr(self, attr)
        if value is None:
            raise ValueError(f"{attr} cannot be None")
        return str(value)
    
    def get_bool(self, attr: str) -> bool:
        """Get a boolean value."""
        value = getattr(self, attr)
        if value is None:
            raise ValueError(f"{attr} cannot be None")
        return bool(value)
    
    def get_int(self, attr: str) -> int:
        """Get an integer value."""
        value = getattr(self, attr)
        if value is None:
            raise ValueError(f"{attr} cannot be None")
        return int(value)
    
    def get_datetime(self, attr: str) -> Optional[datetime]:
        """Get a datetime value."""
        value = getattr(self, attr, None)
        if value is not None and not isinstance(value, datetime):
            raise ValueError(f"{attr} must be a datetime object")
        return value

    def get_nullable_str(self, attr: str) -> Optional[str]:
        """Get a nullable string value."""
        value = getattr(self, attr, None)
        return str(value) if value is not None else None
    
    def get_nullable_int(self, attr: str) -> Optional[int]:
        """Get a nullable integer value."""
        value = getattr(self, attr, None)
        return int(value) if value is not None else None
    
    def get_nullable_bool(self, attr: str) -> Optional[bool]:
        """Get a nullable boolean value."""
        value = getattr(self, attr, None)
        return bool(value) if value is not None else None

class User(Base, ModelMixin):
    """User model for authentication and authorization."""
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    username = Column(String(50), unique=True, nullable=False)
    email = Column(String(255), unique=True, nullable=False)
    password_hash = Column(String(255), nullable=False)
    is_active = Column(Boolean, default=True)
    is_admin = Column(Boolean, default=False)
    failed_login_attempts = Column(Integer, default=0)
    last_login = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    api_keys = relationship("APIKey", back_populates="user", cascade="all, delete-orphan")
    sessions = relationship("Session", back_populates="user", cascade="all, delete-orphan")

    @staticmethod
    def hash_password(password: str) -> str:
        salt = bcrypt.gensalt()
        return bcrypt.hashpw(password.encode(), salt).decode()

    def verify_password(self, password: str) -> bool:
        return bcrypt.checkpw(password.encode(), self.password_hash.encode())

    def to_dict(self) -> Dict[str, Any]:
        """Convert user model to dictionary."""
        last_login = self.get_datetime('last_login')
        created_at = self.get_datetime('created_at')
        updated_at = self.get_datetime('updated_at')
        
        return {
            "id": self.get_id(),
            "username": self.get_str('username'),
            "email": self.get_str('email'),
            "is_active": self.get_bool('is_active'),
            "is_admin": self.get_bool('is_admin'),
            "failed_login_attempts": self.get_int('failed_login_attempts'),
            "last_login": last_login.isoformat() if last_login else None,
            "created_at": created_at.isoformat() if created_at else None,
            "updated_at": updated_at.isoformat() if updated_at else None
        }

    @property
    def active(self) -> bool:
        """Get user active status."""
        return bool(self.is_active)

    @property
    def admin(self) -> bool:
        """Get user admin status."""
        return bool(self.is_admin)

class APIKey(Base, ModelMixin):
    """API key model for authentication."""
    __tablename__ = "api_keys"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    key_hash = Column(String(255), unique=True, nullable=False)
    name = Column(String(50), nullable=False)
    is_active = Column(Boolean, default=True)
    expires_at = Column(DateTime)
    created_at = Column(DateTime, default=datetime.utcnow)
    last_used_at = Column(DateTime)

    # Relationships
    user = relationship("User", back_populates="api_keys")
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert API key model to dictionary."""
        expires_at = self.get_datetime('expires_at')
        created_at = self.get_datetime('created_at')
        last_used_at = self.get_datetime('last_used_at')
        
        return {
            "id": self.get_id(),
            "user_id": self.get_int('user_id'),
            "name": self.get_str('name'),
            "is_active": self.get_bool('is_active'),
            "expires_at": expires_at.isoformat() if expires_at else None,
            "created_at": created_at.isoformat() if created_at else None,
            "last_used_at": last_used_at.isoformat() if last_used_at else None
        }

class Session(Base, ModelMixin):
    """Session model for user sessions."""
    __tablename__ = "sessions"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    session_token = Column(String(255), unique=True, nullable=False)
    expires_at = Column(DateTime, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    last_active_at = Column(DateTime, default=datetime.utcnow)
    user_agent = Column(String(255))
    ip_address = Column(String(45))  # IPv6 support

    # Relationships
    user = relationship("User", back_populates="sessions")

    def to_dict(self) -> Dict[str, Any]:
        """Convert session model to dictionary."""
        expires_at = self.get_datetime('expires_at')
        created_at = self.get_datetime('created_at')
        last_active_at = self.get_datetime('last_active_at')
        
        return {
            "id": self.get_id(),
            "user_id": self.get_int('user_id'),
            "session_token": self.get_str('session_token'),
            "expires_at": expires_at.isoformat() if expires_at else None,
            "created_at": created_at.isoformat() if created_at else None,
            "last_active_at": last_active_at.isoformat() if last_active_at else None,
            "user_agent": self.get_nullable_str('user_agent'),
            "ip_address": self.get_nullable_str('ip_address')
        }

class LinkedInPost(Base, ModelMixin):
    """LinkedIn post model for storing post analytics."""
    __tablename__ = "linkedin_posts"

    id = Column(Integer, primary_key=True)
    post_id = Column(String(255), unique=True, nullable=False)
    impressions = Column(Integer, default=0)
    clicks = Column(Integer, default=0)
    likes = Column(Integer, default=0)
    shares = Column(Integer, default=0)
    comments = Column(Integer, default=0)
    engagement_rate = Column(Float, default=0.0)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    fetched_at = Column(DateTime)

    def to_dict(self) -> Dict[str, Any]:
        """Convert LinkedIn post model to dictionary."""
        created_at = self.get_datetime('created_at')
        updated_at = self.get_datetime('updated_at')
        fetched_at = self.get_datetime('fetched_at')
        
        return {
            "id": self.get_id(),
            "post_id": self.get_str('post_id'),
            "impressions": self.get_int('impressions'),
            "clicks": self.get_int('clicks'),
            "likes": self.get_int('likes'),
            "shares": self.get_int('shares'),
            "comments": self.get_int('comments'),
            "engagement_rate": float(self.get_str('engagement_rate')),
            "created_at": created_at.isoformat() if created_at else None,
            "updated_at": updated_at.isoformat() if updated_at else None,
            "fetched_at": fetched_at.isoformat() if fetched_at else None
        }

# Pydantic models for API requests/responses
class UserCreate(BaseModel):
    username: str
    email: EmailStr
    password: str
    is_admin: bool = False

class UserUpdate(BaseModel):
    username: Optional[str] = None
    email: Optional[EmailStr] = None
    password: Optional[str] = None
    is_active: Optional[bool] = None
    is_admin: Optional[bool] = None

class UserResponse(BaseModel):
    id: int
    username: str
    email: EmailStr
    is_active: bool
    is_admin: bool
    created_at: datetime
    last_login: Optional[datetime]

class LoginRequest(BaseModel):
    username: str
    password: str

class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    refresh_token: Optional[str] = None

class APIKeyCreate(BaseModel):
    name: str
    expires_in_days: Optional[int] = None

class APIKeyResponse(BaseModel):
    id: int
    name: str
    key: str  # Only returned once upon creation
    expires_at: Optional[datetime]
    created_at: datetime
