"""FastAPI middleware for authentication and authorization."""
from typing import Optional, Callable, List
from fastapi import Request, HTTPException, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.security.api_key import APIKeyHeader
from .service import AuthenticationService
from .models import User, Permission

security = HTTPBearer()
api_key_header = APIKeyHeader(name="X-API-Key")

class AuthMiddleware:
    """Authentication middleware."""

    def __init__(self, auth_service: AuthenticationService):
        self.auth_service = auth_service

    async def authenticate_request(
        self, 
        request: Request,
        credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
        api_key: Optional[str] = Depends(api_key_header)
    ) -> Optional[User]:
        """Authenticate request using JWT token or API key."""
        if credentials:
            # JWT authentication
            user = await self.auth_service.validate_token(credentials.credentials)
            if user:
                request.state.user = user
                return user

        if api_key:
            # API key authentication
            result = await self.auth_service.validate_api_key(api_key)
            if result:
                user, api_key = result
                request.state.user = user
                request.state.api_key = api_key
                return user

        return None

    def requires_auth(self) -> Callable:
        """Require authentication for a route."""
        async def dependency(request: Request):
            user = await self.authenticate_request(request)
            if not user:
                raise HTTPException(
                    status_code=401,
                    detail="Not authenticated"
                )
            return user
        return dependency

    def requires_permissions(self, permissions: List[Permission]) -> Callable:
        """Require specific permissions for a route."""
        async def dependency(user: User = Depends(self.requires_auth())):
            for permission in permissions:
                if permission not in user.permissions:
                    raise HTTPException(
                        status_code=403,
                        detail=f"Missing required permission: {permission}"
                    )
            return user
        return dependency

    def requires_role(self, role: str) -> Callable:
        """Require specific role for a route."""
        async def dependency(user: User = Depends(self.requires_auth())):
            if user.role != role:
                raise HTTPException(
                    status_code=403,
                    detail=f"Required role: {role}"
                )
            return user
        return dependency
