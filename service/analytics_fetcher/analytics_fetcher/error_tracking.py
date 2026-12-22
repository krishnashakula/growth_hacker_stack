import logging
from datetime import datetime
from typing import Any, Dict, Literal, Mapping, Optional

import sentry_sdk
from sentry_sdk.integrations.aiohttp import AioHttpIntegration
from sentry_sdk.integrations.logging import LoggingIntegration
from sentry_sdk.integrations.redis import RedisIntegration
from sentry_sdk.integrations.sqlalchemy import SqlalchemyIntegration
from sentry_sdk.types import Event, Hint

SENSITIVE_HEADERS = {"authorization", "cookie", "x-api-key"}


def redact_headers(headers: Mapping[str, Any]) -> Dict[str, Any]:
    """Copy headers with credentials removed."""
    return {
        name: "[REDACTED]" if name.lower() in SENSITIVE_HEADERS else value
        for name, value in headers.items()
    }


class ErrorTracker:
    """Centralized error tracking and monitoring."""

    def __init__(self, service_name: str, environment: str, sentry_dsn: str):
        self.logger = logging.getLogger("error_tracker")
        self.service_name = service_name

        # Initialize Sentry
        sentry_sdk.init(
            dsn=sentry_dsn,
            environment=environment,
            traces_sample_rate=1.0,
            integrations=[
                RedisIntegration(),
                SqlalchemyIntegration(),
                AioHttpIntegration(),
                LoggingIntegration(
                    level=logging.INFO, event_level=logging.ERROR
                ),
            ],
            before_send=self._before_send,
        )

        # Set default tags
        sentry_sdk.set_tag("service", service_name)

    def _before_send(self, event: Event, hint: Hint) -> Optional[Event]:
        """Process event before sending to Sentry."""
        if "exc_info" in hint:
            exc_type, exc_value, tb = hint["exc_info"]

            # Add additional context
            event["extra"] = event.get("extra", {})
            event["extra"]["timestamp"] = datetime.utcnow().isoformat()

            # Sanitize sensitive data
            headers = event.get("request", {}).get("headers")
            if isinstance(headers, dict):
                headers.update(redact_headers(headers))

        return event

    def capture_error(
        self, error: Exception, context: Optional[Dict[str, Any]] = None
    ):
        """Capture and track error with additional context."""
        with sentry_sdk.new_scope() as scope:
            if context:
                for key, value in context.items():
                    scope.set_extra(key, value)

            sentry_sdk.capture_exception(error)

        self.logger.error(f"Error captured: {str(error)}", extra=context or {})

    def capture_message(
        self,
        message: str,
        level: Literal[
            "fatal", "critical", "error", "warning", "info", "debug"
        ] = "error",
        context: Optional[Dict[str, Any]] = None,
    ):
        """Capture a message with severity level."""
        with sentry_sdk.new_scope() as scope:
            if context:
                for key, value in context.items():
                    scope.set_extra(key, value)

            sentry_sdk.capture_message(message, level=level)

        log_method = getattr(self.logger, level, self.logger.error)
        log_method(message, extra=context or {})

    def set_user(
        self,
        user_id: str,
        email: Optional[str] = None,
        username: Optional[str] = None,
    ):
        """Set user context for error tracking."""
        sentry_sdk.set_user(
            {"id": user_id, "email": email, "username": username}
        )

    def set_tag(self, key: str, value: str):
        """Set a tag for error tracking."""
        sentry_sdk.set_tag(key, value)

    def set_context(self, name: str, context: Dict[str, Any]):
        """Add additional context for error tracking."""
        sentry_sdk.set_context(name, context)

    def clear_user(self):
        """Clear user context."""
        sentry_sdk.set_user(None)


def setup_error_tracking(
    service_name: str, environment: str, sentry_dsn: str
) -> ErrorTracker:
    """Initialize error tracking for the service."""
    return ErrorTracker(
        service_name=service_name,
        environment=environment,
        sentry_dsn=sentry_dsn,
    )
