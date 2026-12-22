import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Set, Tuple

import redis.asyncio as redis


@dataclass
class APIKeyConfig:
    """API key configuration settings."""

    key_prefix: str = "api_key"
    rotation_days: int = 90
    grace_period_days: int = 7
    max_keys_per_user: int = 2


class APIKeyManager:
    """API key rotation and management."""

    def __init__(self, config: APIKeyConfig, redis_client: redis.Redis):
        self.config = config
        self.redis = redis_client

    async def create_api_key(self, user_id: str) -> Tuple[str, str]:
        """Create a new API key for user."""
        # Generate new key
        api_key = f"{self.config.key_prefix}_{secrets.token_urlsafe(32)}"
        key_hash = secrets.token_hex(32)

        # Store key info
        key_data: Dict[Any, Any] = {
            "user_id": user_id,
            "created_at": datetime.utcnow().isoformat(),
            "expires_at": (
                datetime.utcnow() + timedelta(days=self.config.rotation_days)
            ).isoformat(),
            "hash": key_hash,
        }

        # Store in Redis
        await self.redis.hset(f"api_keys:{api_key}", mapping=key_data)
        await self.redis.sadd(f"user_api_keys:{user_id}", api_key)

        return api_key, key_hash

    async def rotate_api_key(self, old_key: str) -> Optional[Tuple[str, str]]:
        """Rotate an existing API key."""
        key_data: Dict[Any, Any] = await self.redis.hgetall(
            f"api_keys:{old_key}"
        )
        if not key_data:
            return None

        user_id = key_data["user_id"]

        # Create new key
        new_key, new_hash = await self.create_api_key(user_id)

        # Set grace period for old key
        grace_expiry = datetime.utcnow() + timedelta(
            days=self.config.grace_period_days
        )
        await self.redis.hset(
            f"api_keys:{old_key}", "grace_expires_at", grace_expiry.isoformat()
        )

        return new_key, new_hash

    async def validate_api_key(self, api_key: str, key_hash: str) -> bool:
        """Validate an API key."""
        key_data: Dict[Any, Any] = await self.redis.hgetall(
            f"api_keys:{api_key}"
        )
        if not key_data:
            return False

        # Check hash
        if key_data["hash"] != key_hash:
            return False

        # Check expiration
        expires_at = datetime.fromisoformat(key_data["expires_at"])
        if datetime.utcnow() > expires_at:
            # Check grace period
            grace_expires_at = key_data.get("grace_expires_at")
            if (
                not grace_expires_at
                or datetime.utcnow() > datetime.fromisoformat(grace_expires_at)
            ):
                return False

        return True

    async def revoke_api_key(self, api_key: str):
        """Revoke an API key."""
        key_data: Dict[Any, Any] = await self.redis.hgetall(
            f"api_keys:{api_key}"
        )
        if key_data:
            user_id = key_data["user_id"]
            await self.redis.delete(f"api_keys:{api_key}")
            await self.redis.srem(f"user_api_keys:{user_id}", api_key)

    async def get_user_api_keys(self, user_id: str) -> List[Dict]:
        """Get all API keys for a user."""
        keys: Set[Any] = await self.redis.smembers(f"user_api_keys:{user_id}")
        result = []

        for key in keys:
            key_data: Dict[Any, Any] = await self.redis.hgetall(
                f"api_keys:{key}"
            )
            if key_data:
                result.append(
                    {
                        "key": key,
                        "created_at": key_data["created_at"],
                        "expires_at": key_data["expires_at"],
                        "grace_expires_at": key_data.get("grace_expires_at"),
                    }
                )

        return result

    async def cleanup_expired_keys(self):
        """Clean up expired API keys."""
        async for key in self.redis.scan_iter(match="api_keys:*"):
            key_data: Dict[Any, Any] = await self.redis.hgetall(key)
            if not key_data:
                continue

            expires_at = datetime.fromisoformat(key_data["expires_at"])
            grace_expires_at = key_data.get("grace_expires_at")

            if grace_expires_at:
                grace_expires_at = datetime.fromisoformat(grace_expires_at)
                if datetime.utcnow() > grace_expires_at:
                    await self.revoke_api_key(key.split(":")[1])
            elif datetime.utcnow() > expires_at:
                await self.revoke_api_key(key.split(":")[1])
