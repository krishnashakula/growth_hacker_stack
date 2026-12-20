"""Authentication routes."""
from fastapi import APIRouter, Depends, HTTPException, Request
from typing import Optional
from pydantic import BaseModel, EmailStr
from uuid import UUID

from .service import AuthenticationService
from .middleware import AuthMiddleware
from .models import User, Permission, UserRole, APIKey

router = APIRouter()

class LoginRequest(BaseModel):
    """Login request model."""
    email: EmailStr
    password: str

class LoginResponse(BaseModel):
    """Login response model."""
    access_token: str
    refresh_token: Optional[str] = None
    user: User

class RefreshRequest(BaseModel):
    """Token refresh request model."""
    refresh_token: str

class RefreshResponse(BaseModel):
    """Token refresh response model."""
    access_token: str
    refresh_token: str

class CreateUserRequest(BaseModel):
    """Create user request model."""
    email: EmailStr
    password: str
    full_name: str
    role: UserRole
    permissions: list[Permission]

class CreateAPIKeyRequest(BaseModel):
    """Create API key request model."""
    name: str
    permissions: list[Permission]
    expires_in_days: Optional[int] = 90

class APIKeyResponse(BaseModel):
    """API key response model."""
    key: str
    api_key: APIKey

@router.post("/auth/login", response_model=LoginResponse)
async def login(
    request: Request,
    login_data: LoginRequest,
    auth_service: AuthenticationService = Depends()
):
    """Login endpoint."""
    user, access_token, refresh_token = await auth_service.authenticate(
        login_data.email,
        login_data.password,
        request.client.host,
        request.headers.get("user-agent", "")
    )

    if not user or not access_token:
        raise HTTPException(
            status_code=401,
            detail="Invalid credentials"
        )

    return LoginResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        user=user
    )

@router.post("/auth/refresh", response_model=RefreshResponse)
async def refresh_token(
    refresh_data: RefreshRequest,
    auth_service: AuthenticationService = Depends()
):
    """Refresh token endpoint."""
    access_token, refresh_token = await auth_service.refresh_access_token(
        refresh_data.refresh_token
    )

    if not access_token or not refresh_token:
        raise HTTPException(
            status_code=401,
            detail="Invalid refresh token"
        )

    return RefreshResponse(
        access_token=access_token,
        refresh_token=refresh_token
    )

@router.post("/users", response_model=User)
async def create_user(
    user_data: CreateUserRequest,
    auth_middleware: AuthMiddleware = Depends(),
    auth_service: AuthenticationService = Depends(),
    current_user: User = Depends(AuthMiddleware.requires_permissions([Permission.MANAGE_USERS]))
):
    """Create new user endpoint."""
    try:
        user = await auth_service.create_user(
            email=user_data.email,
            password=user_data.password,
            full_name=user_data.full_name,
            role=user_data.role,
            permissions=user_data.permissions
        )
        return user
    except ValueError as e:
        raise HTTPException(
            status_code=400,
            detail=str(e)
        )

@router.post("/api-keys", response_model=APIKeyResponse)
async def create_api_key(
    key_data: CreateAPIKeyRequest,
    auth_middleware: AuthMiddleware = Depends(),
    auth_service: AuthenticationService = Depends(),
    current_user: User = Depends(AuthMiddleware.requires_permissions([Permission.MANAGE_API_KEYS]))
):
    """Create new API key endpoint."""
    try:
        api_key = await auth_service.create_api_key(
            user_id=current_user.id,
            name=key_data.name,
            permissions=key_data.permissions,
            expires_in_days=key_data.expires_in_days
        )
        return APIKeyResponse(
            key=str(api_key.id),
            api_key=api_key
        )
    except ValueError as e:
        raise HTTPException(
            status_code=400,
            detail=str(e)
        )

@router.delete("/api-keys/{api_key_id}")
async def revoke_api_key(
    api_key_id: UUID,
    auth_middleware: AuthMiddleware = Depends(),
    auth_service: AuthenticationService = Depends(),
    current_user: User = Depends(AuthMiddleware.requires_permissions([Permission.MANAGE_API_KEYS]))
):
    """Revoke API key endpoint."""
    await auth_service.revoke_api_key(api_key_id)
    return {"message": "API key revoked"}
