"""Authentication and authorization service."""

import logging
from datetime import datetime, timedelta
from typing import Optional, Tuple
from uuid import UUID, uuid4

import bcrypt
import jwt
from pydantic import SecretStr

from ..cache import CacheService
from ..settings import AnalyticsSettings
from .models import APIKey, LoginAttempt, Permission, User, UserRole


class AuthenticationService:
    """Authentication and authorization service."""

    def __init__(
        self,
        settings: AnalyticsSettings,
        cache: CacheService,
        logger: logging.Logger,
    ):
        self.settings = settings
        self.cache = cache
        self.logger = logger

    async def create_user(
        self,
        email: str,
        password: str,
        full_name: str,
        role: UserRole,
        permissions: list[Permission],
    ) -> User:
        """Create a new user."""
        # Check if user exists
        if await self._get_user_by_email(email):
            raise ValueError("User already exists")

        # Hash password
        salt = bcrypt.gensalt(rounds=self.settings.security_bcrypt_rounds)
        hashed_password = bcrypt.hashpw(password.encode(), salt)

        # Create user
        user = User(
            email=email,
            hashed_password=SecretStr(hashed_password.decode()),
            full_name=full_name,
            role=role,
            permissions=permissions,
        )

        # Store in cache with expiry
        await self.cache.setex(
            f"user:{user.id}", 86400 * 30, user.model_dump_json()  # 30 days
        )
        await self.cache.setex(
            f"user_email:{email}", 86400 * 30, str(user.id)  # 30 days
        )

        return user

    async def authenticate(
        self, email: str, password: str, ip_address: str, user_agent: str
    ) -> Tuple[Optional[User], Optional[str], Optional[str]]:
        """Authenticate user and return user, access and refresh token."""
        # Record login attempt
        attempt = LoginAttempt(
            email=email,
            ip_address=ip_address,
            user_agent=user_agent,
            successful=False,
        )

        user = await self._get_user_by_email(email)
        if not user:
            await self._record_login_attempt(attempt)
            return None, None, None

        # Check if account is locked
        if (
            user.failed_login_attempts
            >= self.settings.security_max_login_attempts
        ):
            self.logger.warning(f"Account locked for {email}")
            return None, None, None

        # Verify password
        if not bcrypt.checkpw(
            password.encode(), user.hashed_password.get_secret_value().encode()
        ):
            user.failed_login_attempts += 1
            await self._update_user(user)
            await self._record_login_attempt(attempt)
            return None, None, None

        # Reset failed attempts
        if user.failed_login_attempts > 0:
            user.failed_login_attempts = 0
            await self._update_user(user)

        # Create session
        access_token = await self._create_access_token(user)
        refresh_token = (
            await self._create_refresh_token(user)
            if self.settings.enable_refresh_tokens
            else None
        )

        # Update last login
        user.last_login = datetime.utcnow()
        await self._update_user(user)

        # Record successful login
        attempt.successful = True
        await self._record_login_attempt(attempt)

        return user, access_token, refresh_token

    async def validate_token(self, token: str) -> Optional[User]:
        """Validate JWT token and return user."""
        try:
            payload = jwt.decode(
                token,
                self.settings.security_jwt_secret.get_secret_value(),
                algorithms=["HS256"],
            )
            user_id = payload.get("sub")
            if not user_id:
                return None

            # Get user from cache
            user = await self._get_user_by_id(UUID(user_id))
            if not user:
                return None

            # Check if token is in blocklist
            if await self._is_token_blocked(token):
                return None

            return user

        except jwt.InvalidTokenError:
            return None

    async def refresh_access_token(
        self, refresh_token: str
    ) -> Tuple[Optional[str], Optional[str]]:
        """Refresh access token using refresh token."""
        try:
            # Validate refresh token
            payload = jwt.decode(
                refresh_token,
                self.settings.security_jwt_secret.get_secret_value(),
                algorithms=["HS256"],
            )

            user_id = payload.get("sub")
            if not user_id:
                return None, None

            # Check if token is revoked
            if await self._is_token_blocked(refresh_token):
                return None, None

            # Get user
            user = await self._get_user_by_id(UUID(user_id))
            if not user:
                return None, None

            # Generate new tokens
            access_token = await self._create_access_token(user)
            new_refresh_token = await self._create_refresh_token(user)

            # Revoke old refresh token
            await self._block_token(refresh_token)

            return access_token, new_refresh_token

        except jwt.InvalidTokenError:
            return None, None

    async def create_api_key(
        self,
        user_id: UUID,
        name: str,
        permissions: list[Permission],
        expires_in_days: int = 90,
    ) -> APIKey:
        """Create new API key."""
        user = await self._get_user_by_id(user_id)
        if not user:
            raise ValueError("User not found")

        # Check max keys per user
        existing_keys = await self._get_user_api_keys(user_id)
        if len(existing_keys) >= self.settings.api_key_max_per_user:
            raise ValueError("Maximum number of API keys reached")

        # Generate key
        key = uuid4()
        key_hash = bcrypt.hashpw(str(key).encode(), bcrypt.gensalt())

        api_key = APIKey(
            user_id=user_id,
            key_hash=SecretStr(key_hash.decode()),
            name=name,
            permissions=permissions,
            expires_at=datetime.utcnow() + timedelta(days=expires_in_days),
        )

        # Store in cache
        await self.cache.setex(
            f"api_key:{api_key.id}",
            86400 * expires_in_days,
            api_key.model_dump_json(),
        )
        await self.cache.sadd(f"user_api_keys:{user_id}", str(api_key.id))

        return api_key

    async def validate_api_key(
        self, key: str
    ) -> Optional[Tuple[User, APIKey]]:
        """Validate API key and return user and key."""
        # Search through all API keys (not efficient, but works for now)
        async for api_key_id in self.cache.scan_iter(match="api_key:*"):
            api_key_data = await self.cache.get(api_key_id)
            if not api_key_data:
                continue

            api_key = APIKey.model_validate_json(api_key_data)

            # Check if key matches
            if bcrypt.checkpw(
                key.encode(), api_key.key_hash.get_secret_value().encode()
            ):
                # Check if expired
                if api_key.expires_at < datetime.utcnow():
                    return None

                # Get user
                user = await self._get_user_by_id(api_key.user_id)
                if not user:
                    return None

                # Update last used
                api_key.last_used = datetime.utcnow()
                await self.cache.setex(
                    f"api_key:{api_key.id}",
                    86400 * 90,  # 90 days
                    api_key.model_dump_json(),
                )

                return user, api_key

        return None

    async def revoke_api_key(self, api_key_id: UUID):
        """Revoke an API key."""
        api_key_data = await self.cache.get(f"api_key:{api_key_id}")
        if not api_key_data:
            return

        api_key = APIKey.model_validate_json(api_key_data)
        api_key.is_active = False
        await self.cache.setex(
            f"api_key:{api_key_id}",
            86400,  # Keep for 1 day
            api_key.model_dump_json(),
        )

    async def _get_user_by_email(self, email: str) -> Optional[User]:
        """Get user by email."""
        user_id = await self.cache.get(f"user_email:{email}")
        if not user_id:
            return None

        return await self._get_user_by_id(UUID(user_id))

    async def _get_user_by_id(self, user_id: UUID) -> Optional[User]:
        """Get user by ID."""
        user_data = await self.cache.get(f"user:{user_id}")
        if not user_data:
            return None

        return User.model_validate_json(user_data)

    async def _update_user(self, user: User):
        """Update user in cache."""
        user.updated_at = datetime.utcnow()
        await self.cache.setex(
            f"user:{user.id}", 86400 * 30, user.model_dump_json()  # 30 days
        )

    async def _create_access_token(self, user: User) -> str:
        """Create JWT access token."""
        payload = {
            "sub": str(user.id),
            "email": user.email,
            "role": user.role,
            "permissions": [p.value for p in user.permissions],
            "exp": datetime.utcnow()
            + timedelta(minutes=self.settings.security_session_timeout),
        }
        return jwt.encode(
            payload,
            self.settings.security_jwt_secret.get_secret_value(),
            algorithm="HS256",
        )

    async def _create_refresh_token(self, user: User) -> str:
        """Create JWT refresh token."""
        payload = {
            "sub": str(user.id),
            "type": "refresh",
            "exp": datetime.utcnow()
            + timedelta(days=self.settings.refresh_token_expires_days),
        }
        return jwt.encode(
            payload,
            self.settings.security_jwt_secret.get_secret_value(),
            algorithm="HS256",
        )

    async def _record_login_attempt(self, attempt: LoginAttempt):
        """Record login attempt."""
        await self.cache.setex(
            f"login_attempt:{attempt.id}",
            86400,  # Keep for 1 day
            attempt.model_dump_json(),
        )

    async def _is_token_blocked(self, token: str) -> bool:
        """Check if token is blocked."""
        return await self.cache.exists(f"blocked_token:{token}")

    async def _block_token(self, token: str):
        """Block a token."""
        await self.cache.setex(
            f"blocked_token:{token}", 86400, "1"  # Keep for 1 day
        )

    async def _get_user_api_keys(self, user_id: UUID) -> list[APIKey]:
        """Get all API keys for a user."""
        api_key_ids = await self.cache.smembers(f"user_api_keys:{user_id}")
        api_keys = []

        for api_key_id in api_key_ids:
            api_key_data = await self.cache.get(f"api_key:{api_key_id}")
            if api_key_data:
                api_keys.append(APIKey.model_validate_json(api_key_data))

        return api_keys
