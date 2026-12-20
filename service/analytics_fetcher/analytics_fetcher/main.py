import os
import sys
import sentry_sdk
from fastapi import FastAPI, Depends, HTTPException, Request, BackgroundTasks
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from fastapi.responses import JSONResponse
import redis.asyncio as redis
from typing import Optional, List, Any, Dict
from datetime import datetime, timedelta

from .log_config import setup_logging
from .security import SecurityManager, SecurityConfig
from .oauth2 import OAuth2Manager, OAuth2Config
from .api_key import APIKeyManager, APIKeyConfig
from .session import SessionManager, SessionConfig
from .security_middleware import setup_security_middleware
from .settings import AnalyticsSettings
from .models import (
    User, UserCreate, UserUpdate, UserResponse, LoginRequest, TokenResponse, 
    APIKeyCreate, APIKeyResponse, Session as UserSession
)

# Initialize settings
settings = AnalyticsSettings()

# Configure logging
logger = setup_logging(
    service_name="analytics_server",
    log_level=settings.log_level,
    log_file="logs/analytics_server.log"
)

# Initialize error tracking
from .error_tracking import setup_error_tracking
if settings.enable_error_tracking and settings.sentry_dsn:
    error_tracker = setup_error_tracking(
        service_name="analytics_fetcher",
        environment=settings.sentry_environment,
        sentry_dsn=settings.sentry_dsn.get_secret_value()
    )
    logger.info("Sentry error tracking initialized")

# Required imports
from fastapi.responses import RedirectResponse, HTMLResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.docs import get_swagger_ui_html

# Initialize FastAPI app
app = FastAPI(
    title="Analytics Fetcher API",
    description="Enterprise-grade analytics fetcher service with advanced security features",
    version="1.0.0"
)

@app.get("/", response_class=HTMLResponse)
async def root():
    """Root endpoint that provides API information and links."""
    html_content = """
    <html>
        <head>
            <title>Analytics Fetcher API</title>
            <style>
                body { font-family: Arial, sans-serif; margin: 40px; }
                h1 { color: #333; }
                a { color: #0066cc; text-decoration: none; }
                a:hover { text-decoration: underline; }
            </style>
        </head>
        <body>
            <h1>Analytics Fetcher API</h1>
            <p>Welcome to the Analytics Fetcher API service.</p>
            <ul>
                <li><a href="/docs">Interactive API Documentation (Swagger UI)</a></li>
                <li><a href="/redoc">Alternative Documentation (ReDoc)</a></li>
                <li><a href="/health">Service Health Check</a></li>
            </ul>
        </body>
    </html>
    """
    return HTMLResponse(content=html_content)

# Add comprehensive error tracking middleware
@app.middleware("http")
async def error_tracking_middleware(request: Request, call_next):
    """Track errors with Sentry and provide detailed error context."""
    try:
        response = await call_next(request)
        if response.status_code >= 400 and settings.enable_error_tracking:
            with sentry_sdk.push_scope() as scope:
                scope.set_tag("endpoint", request.url.path)
                scope.set_extra("method", request.method)
                scope.set_extra("status_code", response.status_code)
                scope.set_extra("headers", dict(request.headers))
                scope.set_extra("query_params", str(request.query_params))
                scope.set_extra("client_ip", request.client.host if request.client else None)
                if response.status_code >= 500:
                    sentry_sdk.capture_message(
                        f"Server error: {response.status_code}",
                        level="error"
                    )
                else:
                    sentry_sdk.capture_message(
                        f"Client error: {response.status_code}",
                        level="warning"
                    )
        return response
    except Exception as e:
        if settings.enable_error_tracking:
            with sentry_sdk.push_scope() as scope:
                scope.set_tag("endpoint", request.url.path)
                scope.set_extra("method", request.method)
                scope.set_extra("headers", dict(request.headers))
                scope.set_extra("query_params", str(request.query_params))
                scope.set_extra("path_params", str(request.path_params))
                scope.set_extra("client_ip", request.client.host if request.client else None)
                scope.set_level("error")
                sentry_sdk.capture_exception(e)
        logger.exception("Unhandled exception in request")
        raise

# Initialize Redis client
redis_client = redis.Redis(
    host=os.getenv('REDIS_HOST', 'localhost'),
    port=int(os.getenv('REDIS_PORT', 6379)),
    password=os.getenv('REDIS_PASSWORD'),
    db=int(os.getenv('REDIS_DB', 0)),
    decode_responses=True
)

# Initialize security components
security_config = SecurityConfig(
    encryption_key=os.getenv('SECURITY_ENCRYPTION_KEY'),
    jwt_secret=os.getenv('SECURITY_JWT_SECRET'),
    bcrypt_rounds=int(os.getenv('SECURITY_BCRYPT_ROUNDS', 12)),
    session_timeout_minutes=int(os.getenv('SECURITY_SESSION_TIMEOUT', 60)),
    max_login_attempts=int(os.getenv('SECURITY_MAX_LOGIN_ATTEMPTS', 5)),
    lockout_duration_minutes=int(os.getenv('SECURITY_LOCKOUT_DURATION', 15)),
    audit_log_enabled=os.getenv('SECURITY_AUDIT_LOG_ENABLED', 'true').lower() == 'true',
    rate_limit_requests=int(os.getenv('SECURITY_RATE_LIMIT_REQUESTS', 100)),
    rate_limit_window=int(os.getenv('SECURITY_RATE_LIMIT_WINDOW', 3600))
)

oauth2_config = OAuth2Config(
    client_id=os.getenv('OAUTH2_CLIENT_ID', ''),
    client_secret=os.getenv('OAUTH2_CLIENT_SECRET', ''),
    auth_url=os.getenv('OAUTH2_AUTH_URL', ''),
    token_url=os.getenv('OAUTH2_TOKEN_URL', ''),
    redirect_uri=os.getenv('OAUTH2_REDIRECT_URI', ''),
    scopes=os.getenv('OAUTH2_SCOPES', '').split(','),
    token_expire_minutes=int(os.getenv('OAUTH2_TOKEN_EXPIRE_MINUTES', 60))
)

api_key_config = APIKeyConfig(
    key_prefix=os.getenv('API_KEY_PREFIX', 'api_key'),
    rotation_days=int(os.getenv('API_KEY_ROTATION_DAYS', 90)),
    grace_period_days=int(os.getenv('API_KEY_GRACE_PERIOD_DAYS', 7)),
    max_keys_per_user=int(os.getenv('API_KEY_MAX_PER_USER', 2))
)

session_config = SessionConfig(
    session_timeout_minutes=int(os.getenv('SESSION_TIMEOUT_MINUTES', 60)),
    max_sessions_per_user=int(os.getenv('SESSION_MAX_PER_USER', 5)),
    rotation_interval_minutes=int(os.getenv('SESSION_ROTATION_INTERVAL', 15)),
    cleanup_interval_minutes=int(os.getenv('SESSION_CLEANUP_INTERVAL', 30))
)

# Initialize database service
from .database import DatabaseService
db_service = DatabaseService(settings, logger)
if not db_service.initialize():
    logger.error("Failed to initialize database service")
    sys.exit(1)

# Initialize managers
security_manager = SecurityManager(security_config)
oauth2_manager = OAuth2Manager(oauth2_config)
api_key_manager = APIKeyManager(api_key_config, redis_client)
session_manager = SessionManager(session_config, redis_client)

# Setup security middleware
setup_security_middleware(app)

# Setup CORS
from fastapi.middleware.cors import CORSMiddleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # In production, replace with actual origins
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Authentication dependencies
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="token")

async def get_current_user_model(token: str = Depends(oauth2_scheme)) -> User:
    """Get current user model from token."""
    payload = security_manager.verify_jwt_token(token)
    if not payload:
        raise HTTPException(status_code=401, detail="Invalid authentication credentials")
    
    user = db_service.get_user_by_username(payload.get("username"))
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    
    return user

async def get_current_session(token: str = Depends(oauth2_scheme)) -> str:
    """Get current session ID from token."""
    payload = security_manager.verify_jwt_token(token)
    if not payload or "session_id" not in payload:
        raise HTTPException(status_code=401, detail="Invalid session")
    
    session = db_service.get_session(payload["session_id"])
    if not session:
        raise HTTPException(status_code=401, detail="Invalid or expired session")
    
    return str(session.id)

async def get_current_user(token: str = Depends(oauth2_scheme)) -> User:
    """Get current user from OAuth2 token."""
    payload = security_manager.verify_jwt_token(token)
    if not payload:
        raise HTTPException(status_code=401, detail="Invalid authentication credentials")
    
    user_id = payload.get('user_id')
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token payload")
    
    user = db_service.get_user_by_id(user_id)
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    return user

async def validate_api_key(api_key: str, api_key_hash: str) -> bool:
    """Validate API key."""
    return await api_key_manager.validate_api_key(api_key, api_key_hash)

async def validate_session(session_id: str) -> Optional[dict]:
    """Validate session."""
    return await session_manager.validate_session(session_id)

# Middleware stack
@app.middleware("http")
async def error_tracking_middleware(request: Request, call_next):
    """Track errors with Sentry."""
    try:
        response = await call_next(request)
        if response.status_code >= 500 and settings.enable_error_tracking:
            with sentry_sdk.push_scope() as scope:
                scope.set_tag("endpoint", request.url.path)
                scope.set_extra("method", request.method)
                scope.set_extra("status_code", response.status_code)
                sentry_sdk.capture_message(
                    f"Server error: {response.status_code}",
                    level="error"
                )
        return response
    except Exception as e:
        if settings.enable_error_tracking:
            with sentry_sdk.push_scope() as scope:
                scope.set_tag("endpoint", request.url.path)
                scope.set_extra("method", request.method)
                scope.set_extra("headers", dict(request.headers))
                scope.set_extra("query_params", str(request.query_params))
                scope.set_extra("path_params", str(request.path_params))
                sentry_sdk.capture_exception(e)
        logger.exception("Unhandled exception in request")
        raise

@app.middleware("http")
async def rate_limit_middleware(request: Request, call_next):
    """Rate limiting middleware."""
    client = request.client or {}
    client_ip = getattr(client, 'host', None) or request.headers.get('X-Forwarded-For', 'unknown')
    
    if not security_manager.check_rate_limit(client_ip):
        if settings.enable_error_tracking:
            with sentry_sdk.push_scope() as scope:
                scope.set_tag("endpoint", request.url.path)
                scope.set_tag("rate_limited", "true")
                scope.set_extra("client_ip", client_ip)
                sentry_sdk.capture_message(
                    f"Rate limit exceeded for IP: {client_ip}",
                    level="warning"
                )
        raise HTTPException(status_code=429, detail="Too many requests")
    
    response = await call_next(request)
    return response

# Authentication endpoints
@app.post("/auth/register", response_model=UserResponse)
async def register(user: UserCreate, background_tasks: BackgroundTasks):
    """Register a new user."""
    # Check if username already exists
    if db_service.get_user_by_username(user.username):
        raise HTTPException(status_code=400, detail="Username already registered")

    # Create user
    new_user = db_service.create_user(
        username=user.username,
        email=user.email,
        password=user.password,
        is_admin=user.is_admin
    )
    
    if not new_user:
        raise HTTPException(status_code=500, detail="Failed to create user")
    
    # Schedule cleanup task
    background_tasks.add_task(db_service.cleanup_old_sessions)
    
    user_dict = new_user.to_dict()
    return UserResponse(**{
        "id": user_dict["id"],
        "username": user_dict["username"],
        "email": user_dict["email"],
        "is_active": user_dict["is_active"],
        "is_admin": user_dict["is_admin"],
        "created_at": user_dict["created_at"],
        "last_login": user_dict["last_login"]
    })

@app.post("/auth/login", response_model=TokenResponse)
async def login(form_data: LoginRequest):
    """Login endpoint."""
    user = db_service.get_user_by_username(form_data.username)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid credentials")
    
    if not user.is_active:
        raise HTTPException(status_code=401, detail="User account is disabled")
    
    if not security_manager.check_login_attempts(form_data.username):
        raise HTTPException(status_code=429, detail="Too many failed login attempts")
    
    if not user.verify_password(form_data.password):
        db_service.update_login_attempt(user, success=False)
        security_manager.record_failed_login(form_data.username)
        raise HTTPException(status_code=401, detail="Invalid credentials")
    
    # Record successful login
    db_service.update_login_attempt(user, success=True)
    security_manager.record_successful_login(form_data.username)
    
    # Create session with user-agent and IP tracking
    session_token = security_manager.generate_secure_token()
    expires_at = datetime.utcnow() + timedelta(minutes=settings.session_timeout_minutes)
    
    session = db_service.create_session(
        user_id=user.id,
        token=session_token,
        expires_at=expires_at,
        user_agent=str(getattr(form_data, 'user_agent', 'Unknown')),
        ip_address=str(getattr(form_data, 'client_ip', 'Unknown'))
    )
    
    if not session:
        raise HTTPException(status_code=500, detail="Failed to create session")
    
    # Generate JWT token
    is_admin = bool(getattr(user, "is_admin", False))
    token = security_manager.generate_jwt_token(
        user_id=str(getattr(user, "id")),
        permissions=["read:analytics", "write:analytics"] if is_admin else ["read:analytics"]
    )
    
    return TokenResponse(
        access_token=token,
        expires_in=settings.session_timeout_minutes * 60,
        refresh_token=session_token if settings.enable_refresh_tokens else None
    )

@app.post("/auth/logout")
async def logout(session_id: str = Depends(get_current_session)):
    """Logout endpoint."""
    if not db_service.end_session(session_id):
        raise HTTPException(status_code=500, detail="Failed to end session")
    return {"message": "Successfully logged out"}

@app.post("/auth/api-key", response_model=APIKeyResponse)
async def create_api_key(
    api_key: APIKeyCreate,
    current_user: str = Depends(get_current_user)
):
    """Create new API key."""
    # Generate secure token
    key = security_manager.generate_secure_token()
    key_hash = security_manager.hash_data(key)
    
    # Create API key in database
    expires_at = (datetime.utcnow() + timedelta(days=api_key.expires_in_days)) if api_key.expires_in_days else None
    db_key = db_service.create_api_key(
        user_id=current_user.id,
        name=api_key.name,
        key_hash=key_hash,
        expires_in_days=api_key.expires_in_days
    )
    
    if not db_key:
        raise HTTPException(status_code=500, detail="Failed to create API key")
    
    return APIKeyResponse(**{
        "id": getattr(db_key, "id"),
        "name": getattr(db_key, "name"),
        "key": key,  # Only returned once upon creation
        "expires_at": expires_at,
        "created_at": getattr(db_key, "created_at")
    })

@app.post("/auth/api-key/rotate", response_model=APIKeyResponse)
async def rotate_api_key(
    key_id: int,
    current_user: str = Depends(get_current_user)
):
    """Rotate API key."""
    # Get existing key
    old_key = db_service.get_api_key_by_id(key_id)
    if not old_key or old_key.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="API key not found")
    
    # Generate new key
    new_key = security_manager.generate_secure_token()
    new_hash = security_manager.hash_data(new_key)
    
    # Update in database
    updated_key = db_service.rotate_api_key(
        key_id=key_id,
        new_hash=new_hash
    )
    
    if not updated_key:
        raise HTTPException(status_code=500, detail="Failed to rotate API key")
    
    return APIKeyResponse(**{
        "id": getattr(updated_key, "id"),
        "name": getattr(updated_key, "name"),
        "key": new_key,  # Only returned once upon rotation
        "expires_at": getattr(updated_key, "expires_at", None),
        "created_at": getattr(updated_key, "created_at")
    })

# User management endpoints
@app.get("/users/me", response_model=UserResponse)
async def get_current_user_info(current_user: str = Depends(get_current_user)):
    """Get current user information."""
    return UserResponse(
        id=current_user.id,
        username=current_user.username,
        email=current_user.email,
        is_active=current_user.is_active,
        is_admin=current_user.is_admin,
        created_at=current_user.created_at,
        last_login=current_user.last_login
    )

@app.put("/users/me", response_model=UserResponse)
async def update_current_user(
    user_update: UserUpdate,
    current_user: str = Depends(get_current_user)
):
    """Update current user information."""
    updated_user = db_service.update_user(
        user_id=current_user.id,
        **user_update.dict(exclude_unset=True)
    )
    
    if not updated_user:
        raise HTTPException(status_code=500, detail="Failed to update user")
    
        return UserResponse(**{
            "id": getattr(updated_user, "id"),
            "username": getattr(updated_user, "username"),
            "email": getattr(updated_user, "email"),
            "is_active": bool(getattr(updated_user, "is_active")),
            "is_admin": bool(getattr(updated_user, "is_admin")),
            "created_at": getattr(updated_user, "created_at"),
            "last_login": getattr(updated_user, "last_login", None)
        })# Health check endpoints
@app.get("/health")
async def health_check():
    """Health check endpoint."""
    return {"status": "ok"}

@app.get("/health/live")
async def liveness_check():
    """Kubernetes liveness probe endpoint."""
    return {"status": "alive"}

@app.get("/health/ready")
async def readiness_check():
    """Kubernetes readiness probe endpoint."""
    try:
        # Check Redis connection
        await redis_client.ping()
        # You can add more health checks here (e.g., database connections)
        return {"status": "ready"}
    except Exception as e:
        logger.error(f"Health check failed: {e}")
        raise HTTPException(status_code=503, detail=str(e))

# Helper functions
def verify_user_password(_, password: str) -> bool:
    """Verify user password against stored hash."""
    # Implement your password verification logic here
    # This is just a placeholder
    return bool(password)
