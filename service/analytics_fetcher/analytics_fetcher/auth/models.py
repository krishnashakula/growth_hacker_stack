"""Authentication and authorization models."""

from datetime import datetime
from enum import Enum
from typing import List, Optional
from uuid import UUID, uuid4

from pydantic import BaseModel, EmailStr, SecretStr


class UserRole(str, Enum):
    """User roles in the system."""

    ADMIN = "admin"
    ANALYST = "analyst"
    VIEWER = "viewer"


class Permission(str, Enum):
    """Available permissions in the system."""

    READ_ANALYTICS = "read:analytics"
    WRITE_ANALYTICS = "write:analytics"
    MANAGE_USERS = "manage:users"
    MANAGE_API_KEYS = "manage:api_keys"
    VIEW_METRICS = "view:metrics"
    MANAGE_SYSTEM = "manage:system"


class User(BaseModel):
    """User model."""

    id: UUID = uuid4()
    email: EmailStr
    hashed_password: SecretStr
    full_name: str
    role: UserRole
    permissions: List[Permission]
    is_active: bool = True
    failed_login_attempts: int = 0
    last_login: Optional[datetime] = None
    created_at: datetime = datetime.utcnow()
    updated_at: datetime = datetime.utcnow()


class APIKey(BaseModel):
    """API Key model."""

    id: UUID = uuid4()
    user_id: UUID
    key_hash: SecretStr
    name: str
    permissions: List[Permission]
    expires_at: datetime
    last_used: Optional[datetime] = None
    is_active: bool = True
    created_at: datetime = datetime.utcnow()


class Session(BaseModel):
    """User session model."""

    id: UUID = uuid4()
    user_id: UUID
    token_hash: SecretStr
    refresh_token_hash: Optional[SecretStr] = None
    expires_at: datetime
    last_activity: datetime = datetime.utcnow()
    ip_address: str
    user_agent: str
    created_at: datetime = datetime.utcnow()


class LoginAttempt(BaseModel):
    """Login attempt record for security tracking."""

    id: UUID = uuid4()
    email: EmailStr
    ip_address: str
    user_agent: str
    successful: bool
    timestamp: datetime = datetime.utcnow()
