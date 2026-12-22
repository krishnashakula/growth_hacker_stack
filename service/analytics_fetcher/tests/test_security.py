from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest
from cryptography.fernet import Fernet

from ..analytics_fetcher.api_key import APIKeyConfig, APIKeyManager
from ..analytics_fetcher.oauth2 import OAuth2Config, OAuth2Manager
from ..analytics_fetcher.security import SecurityConfig, SecurityManager
from ..analytics_fetcher.session import SessionConfig, SessionManager

# The passwords and tokens marked nosec are made-up fixture values


class TestSecurityManager:
    """Test security manager implementation."""

    @pytest.fixture
    def security_config(self):
        """Create security config fixture."""
        return SecurityConfig(
            encryption_key=Fernet.generate_key().decode(),
            jwt_secret="test_jwt_secret",  # nosec B106
            bcrypt_rounds=4,  # Lower for testing
            session_timeout_minutes=60,
            max_login_attempts=3,
            lockout_duration_minutes=15,
            audit_log_enabled=True,
        )

    @pytest.fixture
    def security_manager(self, security_config):
        """Create security manager fixture."""
        return SecurityManager(security_config)

    def test_password_hashing(self, security_manager):
        """Test password hashing and verification."""
        password = "test_password"  # nosec B105
        hashed = security_manager.hash_password(password)

        assert security_manager.verify_password(password, hashed)
        assert not security_manager.verify_password("wrong_password", hashed)

    def test_jwt_token(self, security_manager):
        """Test JWT token generation and verification."""
        user_id = "test_user"
        permissions = ["read", "write"]

        token = security_manager.generate_jwt_token(user_id, permissions)
        payload = security_manager.verify_jwt_token(token)

        assert payload is not None
        assert payload["user_id"] == user_id
        assert payload["permissions"] == permissions

    def test_rate_limiting(self, security_manager):
        """Test rate limiting."""
        identifier = "test_ip"

        # Should allow configured number of requests
        for _ in range(security_manager.config.rate_limit_requests):
            assert security_manager.check_rate_limit(identifier)

        # Should block additional requests
        assert not security_manager.check_rate_limit(identifier)

    def test_login_attempts(self, security_manager):
        """Test login attempt tracking."""
        identifier = "test_user"

        # Should allow configured number of attempts
        for _ in range(security_manager.config.max_login_attempts):
            assert security_manager.check_login_attempts(identifier)
            security_manager.record_failed_login(identifier)

        # Should block after max attempts
        assert not security_manager.check_login_attempts(identifier)

    def test_sensitive_data_encryption(self, security_manager):
        """Test sensitive data encryption."""
        data = "sensitive_info"
        encrypted = security_manager.encrypt_sensitive_data(data)
        decrypted = security_manager.decrypt_sensitive_data(encrypted)

        assert data == decrypted
        assert data != encrypted

    def test_input_validation(self, security_manager):
        """Test input validation."""
        assert security_manager.validate_input("normal text")
        assert not security_manager.validate_input(
            "<script>alert('xss')</script>"
        )
        assert not security_manager.validate_input("javascript:alert(1)")

    def test_filename_sanitization(self, security_manager):
        """Test filename sanitization."""
        filename = 'mal<ici>ous"file.txt'
        sanitized = security_manager.sanitize_filename(filename)

        assert "<" not in sanitized
        assert ">" not in sanitized
        assert '"' not in sanitized
        assert sanitized.endswith(".txt")


@pytest.mark.asyncio
class TestOAuth2Manager:
    """Test OAuth2 manager implementation."""

    @pytest.fixture
    def oauth2_config(self):
        """Create OAuth2 config fixture."""
        return OAuth2Config(
            client_id="test_client",
            client_secret="test_secret",  # nosec B106
            auth_url="http://auth.test/authorize",
            token_url="http://auth.test/token",
            redirect_uri="http://app.test/callback",
            scopes=["read", "write"],
        )

    @pytest.fixture
    def oauth2_manager(self, oauth2_config):
        """Create OAuth2 manager fixture."""
        return OAuth2Manager(oauth2_config)

    async def test_authorization_url(self, oauth2_manager):
        """Test authorization URL generation."""
        state = "test_state"
        url = await oauth2_manager.get_authorization_url(state)

        assert oauth2_manager.config.client_id in url
        assert oauth2_manager.config.redirect_uri in url
        assert state in url

    async def test_token_exchange(self, oauth2_manager):
        """Test token exchange."""
        with patch("aiohttp.ClientSession.post") as mock_post:
            mock_post.return_value.__aenter__.return_value.status = 200
            mock_post.return_value.__aenter__.return_value.json = AsyncMock(
                return_value={
                    "access_token": "test_token",  # nosec B105
                    "refresh_token": "test_refresh",  # nosec B105
                    "expires_in": 3600,
                }
            )

            token_data = await oauth2_manager.exchange_code_for_token(
                "test_code"
            )

            assert token_data["access_token"] == "test_token"
            assert token_data["refresh_token"] == "test_refresh"

    async def test_refresh_token(self, oauth2_manager):
        """Test token refresh."""
        user_id = "test_user"
        oauth2_manager.tokens[user_id] = {
            "refresh_token": "test_refresh",  # nosec B105
            "expires_at": None,
        }

        with patch("aiohttp.ClientSession.post") as mock_post:
            mock_post.return_value.__aenter__.return_value.status = 200
            mock_post.return_value.__aenter__.return_value.json = AsyncMock(
                return_value={
                    "access_token": "new_token",  # nosec B105
                    "refresh_token": "new_refresh",  # nosec B105
                    "expires_in": 3600,
                }
            )

            token_data = await oauth2_manager.refresh_token(user_id)

            assert token_data["access_token"] == "new_token"
            assert token_data["refresh_token"] == "new_refresh"


@pytest.mark.asyncio
class TestAPIKeyManager:
    """Test API key manager implementation."""

    @pytest.fixture
    def api_key_config(self):
        """Create API key config fixture."""
        return APIKeyConfig(
            key_prefix="test_key",
            rotation_days=90,
            grace_period_days=7,
            max_keys_per_user=2,
        )

    @pytest.fixture
    def redis_mock(self):
        """Create Redis mock."""
        redis_mock = AsyncMock()
        redis_mock.hset = AsyncMock(return_value=1)
        redis_mock.hgetall = AsyncMock(return_value={})
        redis_mock.delete = AsyncMock(return_value=1)
        redis_mock.sadd = AsyncMock(return_value=1)
        redis_mock.srem = AsyncMock(return_value=1)
        redis_mock.smembers = AsyncMock(return_value=set())
        return redis_mock

    @pytest.fixture
    def api_key_manager(self, api_key_config, redis_mock):
        """Create API key manager fixture."""
        return APIKeyManager(api_key_config, redis_mock)

    async def test_create_api_key(self, api_key_manager):
        """Test API key creation."""
        user_id = "test_user"
        api_key, key_hash = await api_key_manager.create_api_key(user_id)

        assert api_key.startswith(api_key_manager.config.key_prefix)
        assert len(key_hash) == 64  # 32 bytes hex

    async def test_validate_api_key(self, api_key_manager):
        """Test API key validation."""
        api_key, key_hash = await api_key_manager.create_api_key("test_user")

        # Mock Redis response
        api_key_manager.redis.hgetall.return_value = {
            "hash": key_hash,
            "user_id": "test_user",
            "created_at": "2023-01-01T00:00:00",
            "expires_at": (datetime.utcnow() + timedelta(days=1)).isoformat(),
        }

        assert await api_key_manager.validate_api_key(api_key, key_hash)

    async def test_rotate_api_key(self, api_key_manager):
        """Test API key rotation."""
        old_key, old_hash = await api_key_manager.create_api_key("test_user")

        # Mock Redis response
        api_key_manager.redis.hgetall.return_value = {
            "hash": old_hash,
            "user_id": "test_user",
            "created_at": "2023-01-01T00:00:00",
            "expires_at": "2024-01-01T00:00:00",
        }

        new_key, new_hash = await api_key_manager.rotate_api_key(old_key)

        assert new_key != old_key
        assert new_hash != old_hash


@pytest.mark.asyncio
class TestSessionManager:
    """Test session manager implementation."""

    @pytest.fixture
    def session_config(self):
        """Create session config fixture."""
        return SessionConfig(
            session_timeout_minutes=60,
            max_sessions_per_user=2,
            rotation_interval_minutes=15,
            cleanup_interval_minutes=30,
        )

    @pytest.fixture
    def redis_mock(self):
        """Create Redis mock."""
        redis_mock = AsyncMock()
        redis_mock.hset = AsyncMock(return_value=1)
        redis_mock.hgetall = AsyncMock(return_value={})
        redis_mock.delete = AsyncMock(return_value=1)
        redis_mock.sadd = AsyncMock(return_value=1)
        redis_mock.srem = AsyncMock(return_value=1)
        redis_mock.smembers = AsyncMock(return_value=set())
        return redis_mock

    @pytest.fixture
    def session_manager(self, session_config, redis_mock):
        """Create session manager fixture."""
        return SessionManager(session_config, redis_mock)

    async def test_create_session(self, session_manager):
        """Test session creation."""
        user_id = "test_user"
        metadata = {"ip": "127.0.0.1"}

        session_id = await session_manager.create_session(user_id, metadata)

        assert len(session_id) == 43  # Base64 URL-safe token
        session_manager.redis.hset.assert_called_once()
        session_manager.redis.sadd.assert_called_once()

    async def test_validate_session(self, session_manager):
        """Test session validation."""
        session_id = await session_manager.create_session("test_user")

        # Mock valid session data
        session_manager.redis.hgetall.return_value = {
            "user_id": "test_user",
            "created_at": "2023-01-01T00:00:00",
            "expires_at": (datetime.utcnow() + timedelta(days=1)).isoformat(),
            "last_activity": "2023-01-01T00:00:00",
        }

        session_data = await session_manager.validate_session(session_id)

        assert session_data is not None
        assert session_data["user_id"] == "test_user"

    async def test_rotate_session(self, session_manager):
        """Test session rotation."""
        old_session_id = await session_manager.create_session("test_user")

        # Mock session data
        session_manager.redis.hgetall.return_value = {
            "user_id": "test_user",
            "created_at": "2023-01-01T00:00:00",
            "expires_at": "2024-01-01T00:00:00",
            "last_activity": "2023-01-01T00:00:00",
        }

        new_session = await session_manager.rotate_session(old_session_id)

        assert new_session is not None
        assert "new_session_id" in new_session
        assert new_session["new_session_id"] != old_session_id
