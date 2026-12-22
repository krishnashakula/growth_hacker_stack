"""Analytics fetcher service settings."""

from enum import Enum
from typing import List, Optional

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class RunMode(str, Enum):
    """Supported run modes for the analytics fetcher."""

    ONCE = "once"
    LOOP = "loop"


class AnalyticsSettings(BaseSettings):
    """Configuration settings for the analytics fetcher service."""

    # Database Configuration
    db_host: str = Field(default="db", alias="DB_HOST")
    db_port: int = Field(default=5432, alias="DB_PORT")
    db_name: str = Field(default="n8n_db", alias="DB_NAME")
    db_user: str = Field(default="n8n_user", alias="DB_USER")
    db_password: Optional[SecretStr] = Field(default=None, alias="DB_PASS")

    # LinkedIn API Configuration
    linkedin_api_key: Optional[SecretStr] = Field(
        default=None, alias="LINKEDIN_API_KEY"
    )
    linkedin_api_secret: Optional[SecretStr] = Field(
        default=None, alias="LINKEDIN_API_SECRET"
    )
    linkedin_person_urn: Optional[str] = Field(
        default=None, alias="LINKEDIN_PERSON_URN"
    )

    # Service Configuration
    fetch_interval_seconds: int = Field(
        default=3600, alias="FETCH_INTERVAL_SECONDS"
    )
    run_mode: RunMode = Field(
        default=RunMode.LOOP, alias="ANALYTICS_FETCHER_RUN_MODE"
    )
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")

    # HTTP Client Configuration
    http_timeout: int = Field(default=30, alias="HTTP_TIMEOUT")
    max_retries: int = Field(default=3, alias="MAX_RETRIES")
    retry_delay: int = Field(default=5, alias="RETRY_DELAY")

    # Health Server Configuration
    enable_health_server: bool = Field(
        default=True, alias="ENABLE_HEALTH_SERVER"
    )
    health_port: int = Field(default=8000, alias="HEALTH_PORT")

    # Security Configuration
    security_encryption_key: SecretStr = Field(
        ..., alias="SECURITY_ENCRYPTION_KEY"
    )
    security_jwt_secret: SecretStr = Field(..., alias="SECURITY_JWT_SECRET")
    security_bcrypt_rounds: int = Field(
        default=12, alias="SECURITY_BCRYPT_ROUNDS"
    )
    security_session_timeout: int = Field(
        default=60, alias="SECURITY_SESSION_TIMEOUT"
    )
    security_max_login_attempts: int = Field(
        default=5, alias="SECURITY_MAX_LOGIN_ATTEMPTS"
    )
    security_lockout_duration: int = Field(
        default=15, alias="SECURITY_LOCKOUT_DURATION"
    )
    security_audit_log_enabled: bool = Field(
        default=True, alias="SECURITY_AUDIT_LOG_ENABLED"
    )
    security_rate_limit_requests: int = Field(
        default=100, alias="SECURITY_RATE_LIMIT_REQUESTS"
    )
    security_rate_limit_window: int = Field(
        default=3600, alias="SECURITY_RATE_LIMIT_WINDOW"
    )

    # Session Configuration
    session_timeout_minutes: int = Field(
        default=60, alias="SESSION_TIMEOUT_MINUTES"
    )
    enable_refresh_tokens: bool = Field(
        default=True, alias="ENABLE_REFRESH_TOKENS"
    )
    refresh_token_expires_days: int = Field(
        default=30, alias="REFRESH_TOKEN_EXPIRES_DAYS"
    )

    # API Key Configuration
    enable_api_keys: bool = Field(default=True, alias="ENABLE_API_KEYS")
    api_key_rotation_days: int = Field(
        default=90, alias="API_KEY_ROTATION_DAYS"
    )
    api_key_grace_period_days: int = Field(
        default=7, alias="API_KEY_GRACE_PERIOD_DAYS"
    )
    api_key_max_per_user: int = Field(default=2, alias="API_KEY_MAX_PER_USER")

    # Rate Limiting Configuration
    enable_rate_limiting: bool = Field(
        default=True, alias="ENABLE_RATE_LIMITING"
    )
    rate_limit_requests: int = Field(default=100, alias="RATE_LIMIT_REQUESTS")
    rate_limit_window: int = Field(
        default=3600, alias="RATE_LIMIT_WINDOW"
    )  # seconds

    # CORS Configuration
    enable_cors: bool = Field(default=True, alias="ENABLE_CORS")
    allowed_origins: List[str] = Field(default=["*"], alias="ALLOWED_ORIGINS")

    # Redis Configuration
    redis_host: str = Field(default="localhost", alias="REDIS_HOST")
    redis_port: int = Field(default=6379, alias="REDIS_PORT")
    redis_password: Optional[SecretStr] = Field(
        default=None, alias="REDIS_PASSWORD"
    )
    redis_db: int = Field(default=0, alias="REDIS_DB")
    redis_ttl: int = Field(
        default=3600, alias="REDIS_TTL"
    )  # Default TTL in seconds
    redis_max_memory: str = Field(default="2gb", alias="REDIS_MAX_MEMORY")
    redis_max_memory_policy: str = Field(
        default="allkeys-lru", alias="REDIS_MAX_MEMORY_POLICY"
    )

    # Error Tracking Configuration
    sentry_dsn: Optional[SecretStr] = Field(default=None, alias="SENTRY_DSN")
    sentry_environment: str = Field(
        default="production", alias="SENTRY_ENVIRONMENT"
    )
    sentry_traces_sample_rate: float = Field(
        default=1.0, alias="SENTRY_TRACES_SAMPLE_RATE"
    )
    sentry_profiles_sample_rate: float = Field(
        default=1.0, alias="SENTRY_PROFILES_SAMPLE_RATE"
    )
    enable_error_tracking: bool = Field(
        default=True, alias="ENABLE_ERROR_TRACKING"
    )

    # Backup Configuration
    backup_interval_hours: int = Field(
        default=24, alias="BACKUP_INTERVAL_HOURS"
    )
    backup_retention_days: int = Field(
        default=30, alias="BACKUP_RETENTION_DAYS"
    )
    backup_encryption_enabled: bool = Field(
        default=True, alias="BACKUP_ENCRYPTION_ENABLED"
    )
    backup_s3_enabled: bool = Field(default=False, alias="BACKUP_S3_ENABLED")
    backup_s3_bucket: str = Field(default="", alias="BACKUP_S3_BUCKET")

    @field_validator("log_level")
    @classmethod
    def validate_log_level(cls, v: str) -> str:
        valid_levels = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
        if v.upper() not in valid_levels:
            raise ValueError(f"log_level must be one of {valid_levels}")
        return v.upper()

    @field_validator("fetch_interval_seconds")
    @classmethod
    def validate_fetch_interval(cls, v: int) -> int:
        if v < 60:
            raise ValueError(
                "fetch_interval_seconds must be at least 60 seconds"
            )
        return v

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )
