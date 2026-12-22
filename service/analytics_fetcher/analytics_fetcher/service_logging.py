import json
import logging
import os
from datetime import datetime
from logging.handlers import RotatingFileHandler
from typing import Any, Dict, MutableMapping, Optional

import structlog
from opentelemetry import trace


def setup_logging(
    service_name: str = "analytics_fetcher",
    log_level: str = "INFO",
    log_format: str = "%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    log_file: Optional[str] = None,
):
    """Setup structured logging with OpenTelemetry integration."""
    # Create logs directory if needed
    if log_file:
        os.makedirs(os.path.dirname(log_file), exist_ok=True)

    # Configure structlog
    structlog.configure(
        processors=[
            structlog.stdlib.filter_by_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.stdlib.add_logger_name,
            structlog.stdlib.add_log_level,
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            add_trace_context,
            structlog.processors.KeyValueRenderer(
                key_order=["timestamp", "level", "event"]
            ),
        ],
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    # Setup root logger
    root_logger = logging.getLogger()
    root_logger.setLevel(getattr(logging, log_level.upper()))

    # Console handler
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(logging.Formatter(log_format))
    root_logger.addHandler(console_handler)

    # File handler if log file specified
    if log_file:
        file_handler = RotatingFileHandler(
            log_file, maxBytes=10 * 1024 * 1024, backupCount=5  # 10MB
        )
        file_handler.setFormatter(logging.Formatter(log_format))
        root_logger.addHandler(file_handler)

    # Create structured logger
    logger = structlog.get_logger(service_name)
    return logger


def add_trace_context(
    logger: Any, method_name: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    """Add OpenTelemetry trace context to log entries."""
    span = trace.get_current_span()
    if span:
        context = span.get_span_context()
        event_dict.update(
            {
                "trace_id": format(context.trace_id, "032x"),
                "span_id": format(context.span_id, "016x"),
                "trace_flags": format(context.trace_flags, "08b"),
            }
        )
    return event_dict


class JsonFormatter(logging.Formatter):
    """JSON formatter for logs."""

    def __init__(self, *args, **kwargs):
        self.default_fields = kwargs.pop("default_fields", {})
        super().__init__(*args, **kwargs)

    def format(self, record: logging.LogRecord) -> str:
        """Format log record as JSON."""
        message = super().format(record)

        # Basic log data
        log_data = {
            "timestamp": datetime.utcnow().isoformat(),
            "logger": record.name,
            "level": record.levelname,
            "message": message,
            "module": record.module,
            "function": record.funcName,
            "line": record.lineno,
        }

        # Add default fields
        log_data.update(self.default_fields)

        # Add trace context if available
        span = trace.get_current_span()
        if span:
            context = span.get_span_context()
            log_data.update(
                {
                    "trace_id": format(context.trace_id, "032x"),
                    "span_id": format(context.span_id, "016x"),
                }
            )

        # Add extra fields from record
        if hasattr(record, "props"):
            log_data.update(record.props)

        return json.dumps(log_data)


class StructuredLogger:
    """Structured logger with context management."""

    def __init__(self, logger_name: str):
        self.logger = structlog.get_logger(logger_name)
        self.context: Dict[str, Any] = {}

    def bind(self, **kwargs):
        """Bind context values to logger."""
        self.context.update(kwargs)
        return self

    def unbind(self, *keys):
        """Remove context values from logger."""
        for key in keys:
            self.context.pop(key, None)
        return self

    def with_context(self, **kwargs):
        """Create a new logger with additional context."""
        new_logger = StructuredLogger(self.logger.name)
        new_logger.context = self.context.copy()
        new_logger.context.update(kwargs)
        return new_logger

    def _log(self, level: str, event: str, **kwargs):
        """Internal logging method."""
        log_data = self.context.copy()
        log_data.update(kwargs)
        getattr(self.logger, level)(event, **log_data)

    def debug(self, event: str, **kwargs):
        """Log debug message."""
        self._log("debug", event, **kwargs)

    def info(self, event: str, **kwargs):
        """Log info message."""
        self._log("info", event, **kwargs)

    def warning(self, event: str, **kwargs):
        """Log warning message."""
        self._log("warning", event, **kwargs)

    def error(self, event: str, **kwargs):
        """Log error message."""
        self._log("error", event, **kwargs)

    def exception(self, event: str, **kwargs):
        """Log exception with traceback."""
        self._log("exception", event, **kwargs)

    def critical(self, event: str, **kwargs):
        """Log critical message."""
        self._log("critical", event, **kwargs)
