import asyncio
import logging
import os
import signal
import sys
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx

from .log_config import setup_logging
from .settings import AnalyticsSettings, RunMode

# Database imports (uncomment when needed)
# from sqlalchemy import create_engine, text
# from sqlalchemy.orm import sessionmaker
# from sqlalchemy.exc import SQLAlchemyError
# from sqlalchemy.pool import QueuePool


@dataclass
class LinkedInPostData:
    """Data structure for LinkedIn post analytics."""

    post_id: str
    impressions: int
    clicks: int
    likes: int
    shares: int = 0
    comments: int = 0
    engagement_rate: float = 0.0
    fetched_at: Optional[str] = None


class DatabaseManager:
    """Manages database connections and operations."""

    def __init__(self, settings: AnalyticsSettings, logger: logging.Logger):
        self.settings = settings
        self.logger = logger
        self.engine = None
        self.session_factory = None
        self._connection_pool = None

    async def initialize(self) -> bool:
        """Initialize database connection with connection pooling."""
        try:
            # Uncomment when SQLAlchemy is available
            # from sqlalchemy import URL, create_engine
            # from sqlalchemy.orm import sessionmaker
            # from sqlalchemy.pool import QueuePool
            #
            # if not self.settings.db_password:
            #     self.logger.error("Database password not configured")
            #     return False
            #
            # db_url = URL.create(
            #     "postgresql+psycopg2",
            #     username=self.settings.db_user,
            #     password=self.settings.db_password.get_secret_value(),
            #     host=self.settings.db_host,
            #     port=self.settings.db_port,
            #     database=self.settings.db_name,
            # )
            #
            # self.engine = create_engine(
            #     db_url,
            #     poolclass=QueuePool,
            #     pool_size=5,
            #     max_overflow=10,
            #     pool_pre_ping=True,
            #     pool_recycle=3600,
            #     connect_args={"connect_timeout": 10}
            # )
            #
            # self.session_factory = sessionmaker(
            #     autocommit=False,
            #     autoflush=False,
            #     bind=self.engine
            # )
            #
            # # Test connection
            # with self.engine.connect() as conn:
            #     self.logger.info(
            #         "Successfully connected to database: "
            #         f"{self.settings.db_host}/{self.settings.db_name}"
            #     )

            self.logger.info("Database connection initialized (placeholder)")
            return True

        except Exception as e:
            self.logger.error(f"Failed to initialize database connection: {e}")
            return False

    async def store_analytics_data(self, data: List[LinkedInPostData]) -> bool:
        """Store analytics data in the database."""
        if not data:
            return True

        try:
            # Uncomment when SQLAlchemy is available
            # if not self.session_factory:
            #     self.logger.error("Database session factory not available")
            #     return False
            #
            # with self.session_factory() as session:
            #     for post_data in data:
            #         # Implement your database storage logic here
            #         # Example: upsert operation
            #         pass
            #     session.commit()

            self.logger.info(
                f"Stored {len(data)} analytics records (placeholder)"
            )
            return True

        except Exception as e:
            self.logger.error(f"Failed to store analytics data: {e}")
            return False


class LinkedInAPIClient:
    """Handles LinkedIn API interactions with retry logic and rate limiting."""

    def __init__(self, settings: AnalyticsSettings, logger: logging.Logger):
        self.settings = settings
        self.logger = logger
        self.client: Optional[httpx.AsyncClient] = None
        self._rate_limit_remaining = 100
        self._rate_limit_reset = None

    async def initialize(self) -> bool:
        """Initialize HTTP client with connection pooling."""
        if self.client:
            await self.client.aclose()

        try:
            limits = httpx.Limits(
                max_keepalive_connections=5, max_connections=10
            )
            timeout = httpx.Timeout(self.settings.http_timeout)
            self.client = httpx.AsyncClient(timeout=timeout, limits=limits)

            # Test connection with retry
            for attempt in range(3):
                try:
                    await self.client.get("https://api.linkedin.com")
                    break
                except Exception as e:
                    if attempt < 2:
                        self.logger.warning(
                            f"Connection attempt {attempt + 1} failed: {e}"
                        )
                        await asyncio.sleep(1)
                    else:
                        raise

            self.logger.info("Successfully initialized HTTP client")
            return True

        except Exception as e:
            self.logger.error(f"Failed to initialize HTTP client: {e}")
            self.client = None
            return False

    async def close(self):
        """Close HTTP client."""
        if self.client:
            await self.client.aclose()

    async def _handle_rate_limit(self, response) -> None:
        """Handle rate limit response."""
        retry_after = int(
            response.headers.get("Retry-After", self.settings.retry_delay)
        )
        self.logger.warning(f"Rate limited, waiting {retry_after} seconds")
        await asyncio.sleep(retry_after)

    async def _handle_server_error(self, attempt: int) -> None:
        """Handle 5xx server error."""
        if attempt < self.settings.max_retries - 1:
            wait_time = self.settings.retry_delay * (2**attempt)
            self.logger.warning(
                f"Server error, retrying in {wait_time} seconds"
            )
            await asyncio.sleep(wait_time)
        else:
            raise

    async def _handle_request_error(
        self, error: Exception, attempt: int
    ) -> None:
        """Handle general request error."""
        if attempt < self.settings.max_retries - 1:
            wait_time = self.settings.retry_delay * (2**attempt)
            self.logger.warning(
                f"Request failed, retrying in {wait_time} seconds: {error}"
            )
            await asyncio.sleep(wait_time)
        else:
            raise

    async def _try_request(
        self, method: str, url: str, **kwargs
    ) -> Optional[Dict[str, Any]]:
        """Make a single HTTP request with error handling."""
        if not self.client:
            raise RuntimeError("HTTP client not initialized")

        try:
            response = await self.client.request(method, url, **kwargs)
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 429:
                await self._handle_rate_limit(e.response)
                return await self._try_request(method, url, **kwargs)
            elif e.response.status_code >= 500:
                # Send error to Sentry
                import sentry_sdk

                sentry_sdk.capture_exception(e)
                await self._handle_server_error(kwargs.get("attempt", 0))
            else:
                # Log client errors (4xx)
                self.logger.error(
                    f"Client error: {e.response.status_code} - "
                    f"{e.response.text}"
                )
                raise
        except httpx.NetworkError as e:
            # Handle network-related errors
            self.logger.error(f"Network error: {str(e)}")
            import sentry_sdk

            sentry_sdk.capture_exception(e)
            await asyncio.sleep(self.settings.retry_delay)
            return await self._try_request(
                method, url, attempt=(kwargs.get("attempt", 0) + 1), **kwargs
            )
        except Exception as e:
            # Catch and log any other unexpected errors
            self.logger.error(f"Unexpected error in API request: {str(e)}")
            import sentry_sdk

            sentry_sdk.capture_exception(e)
            raise
        return None

    async def _make_request(
        self, method: str, url: str, **kwargs
    ) -> Optional[Dict[str, Any]]:
        """Make HTTP request with retry logic."""
        if not self.client:
            if not await self.initialize():
                self.logger.error("Failed to initialize HTTP client")
                return None

        for attempt in range(self.settings.max_retries):
            try:
                result = await self._try_request(method, url, **kwargs)
                if result:
                    return result
            except httpx.HTTPStatusError as e:
                if e.response.status_code >= 500:
                    await self._handle_server_error(attempt)
            except Exception as e:
                await self._handle_request_error(e, attempt)

        return None

    async def fetch_post_analytics(self) -> List[LinkedInPostData]:
        """Fetch LinkedIn post analytics data."""
        if not self.settings.linkedin_api_key:
            self.logger.error("LinkedIn API key not configured")
            return []

        try:
            # Implement actual LinkedIn API calls here
            # This is a placeholder implementation
            self.logger.info("Fetching LinkedIn post analytics...")

            # Simulate API call
            await asyncio.sleep(1)

            # Return mock data
            return [
                LinkedInPostData(
                    post_id="urn:li:share:123",
                    impressions=1000,
                    clicks=50,
                    likes=20,
                    shares=5,
                    comments=3,
                    engagement_rate=7.8,
                ),
                LinkedInPostData(
                    post_id="urn:li:share:456",
                    impressions=2500,
                    clicks=120,
                    likes=45,
                    shares=12,
                    comments=8,
                    engagement_rate=7.4,
                ),
            ]

        except Exception as e:
            self.logger.error(f"Failed to fetch LinkedIn analytics: {e}")
            return []


class AnalyticsFetcherService:
    """Main service class for fetching and processing analytics data."""

    def __init__(self):
        # Initialize event and counters
        self._shutdown_event = asyncio.Event()
        self._fetch_count = 0
        self._error_count = 0
        self._last_fetch_time = None

        # Initialize settings and logger
        self.settings = AnalyticsSettings()
        self.logger = logging.getLogger(__name__)

        # Initialize managers and clients
        self.db_manager = DatabaseManager(self.settings, self.logger)
        self.api_client = LinkedInAPIClient(self.settings, self.logger)
        self._health_server = None
        self._health_thread = None

    async def initialize(self) -> bool:
        """Initialize all service components."""
        try:
            # Load settings
            self.settings = AnalyticsSettings()

            # Setup logging using log_config
            log_dir = os.path.join(
                os.path.dirname(os.path.dirname(__file__)), "logs"
            )
            os.makedirs(log_dir, exist_ok=True)
            log_file = os.path.join(log_dir, "analytics.log")

            self.logger = setup_logging(
                service_name="analytics_fetcher",
                log_level=self.settings.log_level,
                log_file=log_file,
            )

            self.logger.info("Initializing Analytics Fetcher Service...")

            # Initialize database manager
            self.db_manager = DatabaseManager(self.settings, self.logger)
            if not await self.db_manager.initialize():
                self.logger.error("Failed to initialize database manager")
                return False

            # Initialize API client
            self.api_client = LinkedInAPIClient(self.settings, self.logger)
            if not await self.api_client.initialize():
                self.logger.error("Failed to initialize API client")
                return False

            # Setup signal handlers for graceful shutdown
            self._setup_signal_handlers()

            # Initialize health server if enabled
            if self.settings.enable_health_server:
                self._setup_health_server()

            self.logger.info(
                "Analytics Fetcher Service initialized successfully"
            )
            return True

        except Exception as e:
            print(
                f"Failed to initialize service: {e}"
            )  # Only print since logger isn't ready
            return False

    def _setup_signal_handlers(self):
        """Setup signal handlers for graceful shutdown."""

        def signal_handler(signum, frame):
            self.logger.info(
                f"Received signal {signum}, initiating graceful shutdown..."
            )
            self._shutdown_event.set()

        signal.signal(signal.SIGINT, signal_handler)
        signal.signal(signal.SIGTERM, signal_handler)

    def _setup_health_server(self):
        """Setup health server in a separate thread."""
        try:
            from .health_server import HealthServer

            self._health_server = HealthServer(port=self.settings.health_port)

            if not self._health_server:
                self.logger.warning("Could not initialize health server")
                return

            # Start health server in a separate thread
            def run_health_server():
                if self._health_server is not None:
                    self._health_server.run()

            self._health_thread = threading.Thread(
                target=run_health_server, daemon=True
            )
            self._health_thread.start()

            self.logger.info(
                f"Health server started on port {self.settings.health_port}"
            )

        except ImportError:
            self.logger.warning(
                "Health server dependencies not available. "
                "Skipping health server setup."
            )
            self._health_server = None
        except Exception as e:
            self.logger.error(f"Failed to setup health server: {e}")
            self._health_server = None

    def _update_health_status(self, **kwargs):
        """Update health server status."""
        if self._health_server is not None:
            try:
                self._health_server.update_status(**kwargs)
            except Exception as e:
                self.logger.error(f"Failed to update health status: {e}")
        else:
            self.logger.debug(
                "Health server not available, skipping status update"
            )

    async def fetch_and_process_analytics(self) -> bool:
        """Main method to fetch and process analytics data."""
        try:
            self.logger.info("Starting analytics fetch cycle...")

            # Fetch data from LinkedIn API
            analytics_data = await self.api_client.fetch_post_analytics()

            if not analytics_data:
                self.logger.warning("No analytics data received")
                return False

            self.logger.info(
                f"Fetched {len(analytics_data)} analytics records"
            )

            # Process and store data
            if await self.db_manager.store_analytics_data(analytics_data):
                self.logger.info(
                    "Analytics data processed and stored successfully"
                )

                # Update health metrics
                self._fetch_count += 1
                self._last_fetch_time = datetime.now(timezone.utc).isoformat()
                self._update_health_status(
                    fetch_count=self._fetch_count,
                    last_fetch_time=self._last_fetch_time,
                )

                return True
            else:
                self.logger.error("Failed to store analytics data")
                self._error_count += 1
                self._update_health_status(error_count=self._error_count)
                return False

        except Exception as e:
            self.logger.error(
                f"Error during analytics fetch cycle: {e}", exc_info=True
            )
            self._error_count += 1
            self._update_health_status(error_count=self._error_count)
            return False

    async def run_once(self):
        """Run the service once."""
        self.logger.info("Running in 'once' mode")
        success = await self.fetch_and_process_analytics()
        if success:
            self.logger.info("Single run completed successfully")
        else:
            self.logger.error("Single run failed")
            sys.exit(1)

    async def run_loop(self):
        """Run the service in a continuous loop."""
        self.logger.info(
            "Starting polling loop with interval: "
            f"{self.settings.fetch_interval_seconds} seconds"
        )

        while not self._shutdown_event.is_set():
            try:
                await self.fetch_and_process_analytics()

                # Wait for next cycle or shutdown signal
                try:
                    await asyncio.wait_for(
                        self._shutdown_event.wait(),
                        timeout=self.settings.fetch_interval_seconds,
                    )
                    break  # Shutdown signal received
                except asyncio.TimeoutError:
                    continue  # Continue to next cycle

            except Exception as e:
                self.logger.error(
                    f"Unexpected error in polling loop: {e}", exc_info=True
                )
                # Wait before retrying
                await asyncio.sleep(
                    min(60, self.settings.fetch_interval_seconds)
                )

    async def shutdown(self):
        """Gracefully shutdown the service."""
        self.logger.info("Shutting down Analytics Fetcher Service...")

        # Update health status to indicate shutdown
        self._update_health_status(status="shutting_down")

        if self.api_client:
            await self.api_client.close()

        self.logger.info("Service shutdown complete")


async def main():
    """Main entry point for the analytics fetcher service."""
    service = AnalyticsFetcherService()

    try:
        if not await service.initialize():
            sys.exit(1)

        if service.settings.run_mode == RunMode.ONCE:
            await service.run_once()
        elif service.settings.run_mode == RunMode.LOOP:
            await service.run_loop()
        else:
            service.logger.error(
                f"Invalid run mode: {service.settings.run_mode}"
            )
            sys.exit(1)

    except KeyboardInterrupt:
        service.logger.info("Received keyboard interrupt")
    except Exception as e:
        service.logger.critical(f"Critical error in main: {e}", exc_info=True)
        sys.exit(1)
    finally:
        await service.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
