"""Service-specific logging wrapper."""
import logging
from .settings import AnalyticsSettings

class ServiceLogger:
    """Manages service-specific logging."""
    
    def __init__(self, settings: AnalyticsSettings):
        self.settings = settings
        self.logger = logging.getLogger("analytics_fetcher")
        self.logger.setLevel(settings.log_level)
