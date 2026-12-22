import logging
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy import URL, Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import scoped_session, sessionmaker
from sqlalchemy.orm.session import Session as SQLAlchemySession
from sqlalchemy.pool import QueuePool

from .models import APIKey, Base, LinkedInPost
from .models import Session as UserSession
from .models import User
from .settings import AnalyticsSettings


class DatabaseService:
    """Service class for database operations with connection pooling."""

    def __init__(self, settings: AnalyticsSettings, logger: logging.Logger):
        self.settings = settings
        self.logger = logger
        self.engine: Optional[Engine] = None
        self._session_factory: Optional[scoped_session] = None

    def initialize(self) -> bool:
        """Initialize database connection with connection pooling."""
        try:
            if not self.settings.db_password:
                self.logger.error("Database password not configured")
                return False

            db_url = URL.create(
                "postgresql+psycopg2",
                username=self.settings.db_user,
                password=self.settings.db_password.get_secret_value(),
                host=self.settings.db_host,
                port=self.settings.db_port,
                database=self.settings.db_name,
            )

            self.engine = create_engine(
                db_url,
                poolclass=QueuePool,
                pool_size=5,
                max_overflow=10,
                pool_pre_ping=True,
                pool_recycle=3600,
                connect_args={
                    "connect_timeout": 10,
                    "application_name": "analytics_fetcher",
                },
            )

            # Set up session factory
            self._session_factory = scoped_session(
                sessionmaker(
                    autocommit=False,
                    autoflush=False,
                    # callers read the returned rows after the session closes
                    expire_on_commit=False,
                    bind=self.engine,
                )
            )

            # Create tables if they don't exist
            Base.metadata.create_all(self.engine)

            # Test connection
            with self.get_session() as session:
                session.execute(text("SELECT 1"))
                self.logger.info(
                    "Successfully connected to database: "
                    f"{self.settings.db_host}/{self.settings.db_name}"
                )

            return True

        except Exception as e:
            self.logger.error(f"Failed to initialize database: {e}")
            return False

    def get_session(self) -> SQLAlchemySession:
        """Get a database session."""
        if not self._session_factory:
            raise RuntimeError("Database service not initialized")
        return self._session_factory()

    def close_session(self, session: SQLAlchemySession):
        """Close a database session."""
        if session:
            session.close()

    def commit_session(self, session: SQLAlchemySession):
        """Commit a database session."""
        if session:
            try:
                session.commit()
            except Exception:
                session.rollback()
                raise

    def _extract_value(self, value: Any) -> Any:
        """Extract the actual value from an SQLAlchemy column or attribute."""
        if hasattr(value, "_value"):
            return value._value()
        return value

    def get_user_by_id(self, user_id: int) -> Optional[User]:
        """Get user by ID."""
        try:
            with self.get_session() as session:
                return session.query(User).filter(User.id == user_id).first()
        except SQLAlchemyError as e:
            self.logger.error(f"Failed to get user by ID: {e}")
            return None

    # User operations
    def create_user(
        self, username: str, email: str, password: str, is_admin: bool = False
    ) -> Optional[User]:
        """Create a new user."""
        try:
            session = self.get_session()
            try:
                user = User(
                    username=username,
                    email=email,
                    password_hash=User.hash_password(password),
                    is_admin=is_admin,
                )
                session.add(user)
                self.commit_session(session)
                return user
            finally:
                self.close_session(session)
        except SQLAlchemyError as e:
            self.logger.error(f"Failed to create user: {e}")
            return None

    def get_user_by_username(self, username: str) -> Optional[User]:
        """Get user by username."""
        try:
            session = self.get_session()
            try:
                return (
                    session.query(User)
                    .filter(User.username == username)
                    .first()
                )
            finally:
                self.close_session(session)
        except SQLAlchemyError as e:
            self.logger.error(f"Failed to get user: {e}")
            return None

    def update_login_attempt(self, user: User, success: bool) -> bool:
        """Update user login attempt status."""
        try:
            with self.get_session() as session:
                db_user = session.merge(user)
                if success:
                    setattr(db_user, "failed_login_attempts", 0)
                    setattr(db_user, "last_login", datetime.utcnow())
                else:
                    current_attempts = getattr(
                        db_user, "failed_login_attempts", 0
                    )
                    setattr(
                        db_user, "failed_login_attempts", current_attempts + 1
                    )
                session.commit()
                return True
        except SQLAlchemyError as e:
            self.logger.error(f"Failed to update login attempt: {e}")
            return False

    # API key operations
    def create_api_key(
        self,
        user_id: int,
        name: str,
        key_hash: str,
        expires_in_days: Optional[int] = None,
    ) -> Optional[APIKey]:
        """Create a new API key."""
        try:
            with self.get_session() as session:
                api_key = APIKey(
                    user_id=user_id,
                    name=name,
                    key_hash=key_hash,
                    expires_at=(
                        datetime.utcnow() + timedelta(days=expires_in_days)
                        if expires_in_days
                        else None
                    ),
                )
                session.add(api_key)
                session.commit()
                return api_key
        except SQLAlchemyError as e:
            self.logger.error(f"Failed to create API key: {e}")
            return None

    def get_api_key(self, key_hash: str) -> Optional[APIKey]:
        """Get API key by hash."""
        try:
            with self.get_session() as session:
                return (
                    session.query(APIKey)
                    .filter(
                        APIKey.key_hash == key_hash, APIKey.is_active.is_(True)
                    )
                    .first()
                )
        except SQLAlchemyError as e:
            self.logger.error(f"Failed to get API key: {e}")
            return None

    # Session operations
    def create_session(
        self,
        user_id: int,
        token: str,
        expires_at: datetime,
        user_agent: str,
        ip_address: str,
    ) -> Optional[UserSession]:
        """Create a new user session."""
        try:
            with self.get_session() as session:
                user_session = UserSession(
                    user_id=user_id,
                    session_token=token,
                    expires_at=expires_at,
                    user_agent=user_agent,
                    ip_address=ip_address,
                )
                session.add(user_session)
                session.commit()
                return user_session
        except SQLAlchemyError as e:
            self.logger.error(f"Failed to create session: {e}")
            return None

    def get_session_by_token(self, token: str) -> Optional[UserSession]:
        """Get session by token."""
        try:
            with self.get_session() as session:
                return (
                    session.query(UserSession)
                    .filter(
                        UserSession.session_token == token,
                        UserSession.expires_at > datetime.utcnow(),
                    )
                    .first()
                )
        except SQLAlchemyError as e:
            self.logger.error(f"Failed to get session: {e}")
            return None

    # LinkedIn post operations
    def store_linkedin_posts(self, posts: List[Dict[str, Any]]) -> bool:
        """Store LinkedIn post analytics data."""
        try:
            with self.get_session() as session:
                for post_data in posts:
                    post = LinkedInPost(
                        post_id=post_data["post_id"],
                        impressions=post_data.get("impressions", 0),
                        clicks=post_data.get("clicks", 0),
                        likes=post_data.get("likes", 0),
                        shares=post_data.get("shares", 0),
                        comments=post_data.get("comments", 0),
                        engagement_rate=post_data.get("engagement_rate", 0.0),
                        fetched_at=datetime.utcnow(),
                    )
                    session.merge(post)
                return True
        except SQLAlchemyError as e:
            self.logger.error(f"Failed to store LinkedIn posts: {e}")
            return False

    def get_linkedin_posts(self, limit: int = 100) -> List[LinkedInPost]:
        """Get recent LinkedIn posts."""
        try:
            with self.get_session() as session:
                return (
                    session.query(LinkedInPost)
                    .order_by(LinkedInPost.fetched_at.desc())
                    .limit(limit)
                    .all()
                )
        except SQLAlchemyError as e:
            self.logger.error(f"Failed to get LinkedIn posts: {e}")
            return []

    def cleanup_old_sessions(self) -> bool:
        """Clean up expired sessions."""
        try:
            session = self.get_session()
            try:
                session.query(UserSession).filter(
                    UserSession.expires_at <= datetime.utcnow()
                ).delete()
                self.commit_session(session)
                return True
            finally:
                self.close_session(session)
        except SQLAlchemyError as e:
            self.logger.error(f"Failed to cleanup old sessions: {e}")
            return False

    def end_session(self, session_id: int) -> bool:
        """End a specific session."""
        try:
            with self.get_session() as session:
                result = (
                    session.query(UserSession)
                    .filter(UserSession.id == session_id)
                    .delete()
                )
                session.commit()
                return result > 0
        except SQLAlchemyError as e:
            self.logger.error(f"Failed to end session: {e}")
            return False

    def get_api_key_by_id(self, key_id: int) -> Optional[APIKey]:
        """Get API key by ID."""
        try:
            with self.get_session() as session:
                return (
                    session.query(APIKey).filter(APIKey.id == key_id).first()
                )
        except SQLAlchemyError as e:
            self.logger.error(f"Failed to get API key: {e}")
            return None

    def rotate_api_key(self, key_id: int, new_hash: str) -> Optional[APIKey]:
        """Rotate an API key."""
        try:
            with self.get_session() as session:
                api_key = (
                    session.query(APIKey).filter(APIKey.id == key_id).first()
                )
                if api_key:
                    api_key.key_hash = new_hash
                    session.commit()
                    return api_key
                return None
        except SQLAlchemyError as e:
            self.logger.error(f"Failed to rotate API key: {e}")
            return None

    def update_user(self, user_id: int, **updates) -> Optional[User]:
        """Update user information."""
        if password := updates.pop("password", None):
            updates["password_hash"] = User.hash_password(password)
        try:
            with self.get_session() as session:
                user = session.query(User).filter(User.id == user_id).first()
                if user:
                    for key, value in updates.items():
                        if hasattr(user, key):
                            setattr(user, key, value)
                    session.commit()
                    return user
                return None
        except SQLAlchemyError as e:
            self.logger.error(f"Failed to update user: {e}")
            return None

    def close(self):
        """Close database connections."""
        if self._session_factory:
            self._session_factory.remove()
        if self.engine:
            self.engine.dispose()
