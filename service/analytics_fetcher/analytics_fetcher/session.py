import json
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Dict, Optional, Set

import redis.asyncio as redis


@dataclass
class SessionConfig:
    """Session configuration settings."""

    session_timeout_minutes: int = 60
    max_sessions_per_user: int = 5
    rotation_interval_minutes: int = 15
    cleanup_interval_minutes: int = 30


class SessionManager:
    """Secure session management."""

    def __init__(self, config: SessionConfig, redis_client: redis.Redis):
        self.config = config
        self.redis = redis_client

    async def create_session(
        self, user_id: str, metadata: Optional[Dict[str, Any]] = None
    ) -> str:
        """Create a new session."""
        # Generate session ID
        session_id = secrets.token_urlsafe(32)

        # Session data
        session_data: Dict[Any, Any] = {
            "user_id": user_id,
            "created_at": datetime.utcnow().isoformat(),
            "expires_at": (
                datetime.utcnow()
                + timedelta(minutes=self.config.session_timeout_minutes)
            ).isoformat(),
            "last_activity": datetime.utcnow().isoformat(),
            "metadata": json.dumps(metadata or {}),
        }

        # Store in Redis
        await self.redis.hset(f"session:{session_id}", mapping=session_data)
        await self.redis.sadd(f"user_sessions:{user_id}", session_id)

        # Enforce max sessions per user
        await self._enforce_session_limit(user_id)

        return session_id

    async def validate_session(
        self, session_id: str
    ) -> Optional[Dict[str, Any]]:
        """Validate and update session."""
        session_data: Dict[Any, Any] = await self.redis.hgetall(
            f"session:{session_id}"
        )
        if not session_data:
            return None

        # Check expiration
        expires_at = datetime.fromisoformat(session_data["expires_at"])
        if datetime.utcnow() > expires_at:
            await self.end_session(session_id)
            return None

        # Update last activity
        session_data["last_activity"] = datetime.utcnow().isoformat()
        await self.redis.hset(
            f"session:{session_id}",
            "last_activity",
            session_data["last_activity"],
        )

        # Check if session needs rotation
        last_activity = datetime.fromisoformat(session_data["last_activity"])
        if datetime.utcnow() - last_activity > timedelta(
            minutes=self.config.rotation_interval_minutes
        ):
            return await self.rotate_session(session_id)

        return session_data

    async def rotate_session(
        self, old_session_id: str
    ) -> Optional[Dict[str, Any]]:
        """Rotate session to a new ID."""
        old_session: Dict[Any, Any] = await self.redis.hgetall(
            f"session:{old_session_id}"
        )
        if not old_session:
            return None

        # Create new session
        new_session_id = secrets.token_urlsafe(32)
        user_id = old_session["user_id"]

        # Transfer data to new session
        await self.redis.hset(f"session:{new_session_id}", mapping=old_session)
        await self.redis.sadd(f"user_sessions:{user_id}", new_session_id)

        # End old session
        await self.end_session(old_session_id)

        return {"new_session_id": new_session_id, **old_session}

    async def end_session(self, session_id: str):
        """End a session."""
        session_data: Dict[Any, Any] = await self.redis.hgetall(
            f"session:{session_id}"
        )
        if session_data:
            user_id = session_data["user_id"]
            await self.redis.delete(f"session:{session_id}")
            await self.redis.srem(f"user_sessions:{user_id}", session_id)

    async def end_all_user_sessions(self, user_id: str):
        """End all sessions for a user."""
        session_ids: Set[Any] = await self.redis.smembers(
            f"user_sessions:{user_id}"
        )
        for session_id in session_ids:
            await self.end_session(session_id)

    async def _enforce_session_limit(self, user_id: str):
        """Enforce maximum sessions per user."""
        session_ids: Set[Any] = await self.redis.smembers(
            f"user_sessions:{user_id}"
        )
        if len(session_ids) > self.config.max_sessions_per_user:
            # Get sessions sorted by last activity
            sessions = []
            for session_id in session_ids:
                session_data: Dict[Any, Any] = await self.redis.hgetall(
                    f"session:{session_id}"
                )
                if session_data:
                    sessions.append(
                        (
                            session_id,
                            datetime.fromisoformat(
                                session_data["last_activity"]
                            ),
                        )
                    )

            # Sort by last activity (oldest first)
            sessions.sort(key=lambda x: x[1])

            # End oldest sessions
            for session_id, _ in sessions[
                : -self.config.max_sessions_per_user
            ]:
                await self.end_session(session_id)

    async def cleanup_expired_sessions(self):
        """Clean up expired sessions."""
        async for key in self.redis.scan_iter(match="session:*"):
            session_data = await self.redis.hgetall(key)
            if not session_data:
                continue

            expires_at = datetime.fromisoformat(session_data["expires_at"])
            if datetime.utcnow() > expires_at:
                await self.end_session(key.split(":")[1])
