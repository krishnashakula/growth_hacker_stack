import json
import logging
from typing import Any, AsyncIterator, Dict, Optional, Set

import redis.asyncio as redis

from .settings import AnalyticsSettings


class CacheService:
    """Service for Redis caching with serialization and error handling."""

    def __init__(self, settings: AnalyticsSettings, logger: logging.Logger):
        self.settings = settings
        self.logger = logger
        self.redis: Optional[redis.Redis] = None

    async def initialize(self) -> bool:
        """Initialize Redis connection."""
        try:
            self.redis = redis.Redis(
                host=self.settings.redis_host,
                port=self.settings.redis_port,
                password=(
                    self.settings.redis_password.get_secret_value()
                    if self.settings.redis_password
                    else None
                ),
                db=self.settings.redis_db,
                decode_responses=True,
                socket_timeout=5,
                socket_connect_timeout=5,
                retry_on_timeout=True,
            )

            # Test connection
            await self.redis.ping()
            self.logger.info("Successfully connected to Redis")
            return True

        except Exception as e:
            self.logger.error(f"Failed to initialize Redis: {e}")
            return False

    async def get(self, key: str, default: Any = None) -> Any:
        """Get value from cache."""
        try:
            if not self.redis:
                return default

            value = await self.redis.get(key)
            if value is None:
                return default

            return json.loads(value)

        except Exception as e:
            self.logger.error(f"Failed to get from cache: {e}")
            return default

    async def set(
        self, key: str, value: Any, expires: Optional[int] = None
    ) -> bool:
        """Set value in cache with optional expiration in seconds."""
        try:
            if not self.redis:
                return False

            await self.redis.set(key, json.dumps(value), ex=expires)
            return True

        except Exception as e:
            self.logger.error(f"Failed to set cache: {e}")
            return False

    async def delete(self, key: str) -> bool:
        """Delete value from cache."""
        try:
            if not self.redis:
                return False

            await self.redis.delete(key)
            return True

        except Exception as e:
            self.logger.error(f"Failed to delete cache key: {e}")
            return False

    async def exists(self, key: str) -> bool:
        """Check if key exists in cache."""
        try:
            if not self.redis:
                return False

            return await self.redis.exists(key) > 0

        except Exception as e:
            self.logger.error(f"Failed to check cache existence: {e}")
            return False

    async def increment(self, key: str, amount: int = 1) -> Optional[int]:
        """Increment counter by amount."""
        try:
            if not self.redis:
                return None

            return await self.redis.incrby(key, amount)

        except Exception as e:
            self.logger.error(f"Failed to increment counter: {e}")
            return None

    async def decrement(self, key: str, amount: int = 1) -> Optional[int]:
        """Decrement counter by amount."""
        try:
            if not self.redis:
                return None

            return await self.redis.decrby(key, amount)

        except Exception as e:
            self.logger.error(f"Failed to decrement counter: {e}")
            return None

    async def get_list(self, key: str) -> list:
        """Get list from cache."""
        try:
            if not self.redis:
                return []

            return [
                json.loads(item)
                for item in await self.redis.lrange(key, 0, -1)
            ]

        except Exception as e:
            self.logger.error(f"Failed to get list from cache: {e}")
            return []

    async def push_to_list(
        self, key: str, value: Any, max_length: Optional[int] = None
    ) -> bool:
        """Push value to list with optional max length."""
        try:
            if not self.redis:
                return False

            async with self.redis.pipeline() as pipe:
                await pipe.lpush(key, json.dumps(value))
                if max_length:
                    await pipe.ltrim(key, 0, max_length - 1)
                await pipe.execute()
            return True

        except Exception as e:
            self.logger.error(f"Failed to push to list: {e}")
            return False

    async def set_hash(self, key: str, mapping: dict) -> bool:
        """Set hash mapping in cache."""
        try:
            if not self.redis:
                return False

            serialized = {k: json.dumps(v) for k, v in mapping.items()}
            await self.redis.hmset(key, serialized)
            return True

        except Exception as e:
            self.logger.error(f"Failed to set hash: {e}")
            return False

    async def get_hash(self, key: str) -> dict:
        """Get hash mapping from cache."""
        try:
            if not self.redis:
                return {}

            result = await self.redis.hgetall(key)
            return {k: json.loads(v) for k, v in result.items()}

        except Exception as e:
            self.logger.error(f"Failed to get hash: {e}")
            return {}

    async def clear_pattern(self, pattern: str) -> bool:
        """Clear all keys matching pattern."""
        try:
            if not self.redis:
                return False

            keys = await self.redis.keys(pattern)
            if keys:
                await self.redis.delete(*keys)
            return True

        except Exception as e:
            self.logger.error(f"Failed to clear pattern: {e}")
            return False

    async def setex(self, key: str, ttl: int, value: Any) -> bool:
        """Set value in cache with a mandatory expiration in seconds."""
        return await self.set(key, value, expires=ttl)

    def _client(self) -> redis.Redis:
        """Get the Redis client, or fail if it is not connected."""
        if not self.redis:
            raise RuntimeError("Cache service not initialized")
        return self.redis

    async def hget(self, key: str, field: str) -> Any:
        """Get a raw hash field."""
        return await self._client().hget(key, field)

    async def hgetall(self, key: str) -> Dict[Any, Any]:
        """Get all raw hash fields."""
        return await self._client().hgetall(key)

    async def sadd(self, key: str, *members: str) -> int:
        """Add members to a set."""
        return await self._client().sadd(key, *members)

    async def smembers(self, key: str) -> Set[Any]:
        """Get all members of a set."""
        return await self._client().smembers(key)

    def scan_iter(self, match: str) -> AsyncIterator[Any]:
        """Iterate over the keys matching a pattern."""
        return self._client().scan_iter(match=match)

    def pipeline(self) -> Any:
        """Get a Redis pipeline."""
        return self._client().pipeline()

    async def close(self):
        """Close Redis connection."""
        if self.redis:
            await self.redis.close()
