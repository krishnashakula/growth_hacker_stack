from typing import Dict, Optional

from fastapi import FastAPI, Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Middleware to add security headers to responses."""

    def __init__(
        self,
        app: ASGIApp,
        csp_policy: Optional[Dict[str, str]] = None,
        hsts_max_age: int = 31536000,
    ):
        super().__init__(app)
        self.csp_policy = csp_policy or self.get_default_csp_policy()
        self.hsts_max_age = hsts_max_age

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)

        # Content Security Policy
        csp_value = self.build_csp_header()
        response.headers["Content-Security-Policy"] = csp_value

        # HTTP Strict Transport Security
        response.headers["Strict-Transport-Security"] = (
            f"max-age={self.hsts_max_age}; includeSubDomains; preload"
        )

        # Other security headers
        response.headers.update(
            {
                "X-Content-Type-Options": "nosniff",
                "X-Frame-Options": "DENY",
                "X-XSS-Protection": "1; mode=block",
                "Referrer-Policy": "strict-origin-when-cross-origin",
                "Permissions-Policy": (
                    "geolocation=(), microphone=(), camera=()"
                ),
                "Cross-Origin-Opener-Policy": "same-origin",
                "Cross-Origin-Resource-Policy": "same-origin",
                "Cross-Origin-Embedder-Policy": "require-corp",
            }
        )

        return response

    @staticmethod
    def get_default_csp_policy() -> Dict[str, str]:
        """Get default Content Security Policy."""
        return {
            "default-src": "'self'",
            "script-src": "'self' 'unsafe-inline' 'unsafe-eval'",
            "style-src": "'self' 'unsafe-inline'",
            "img-src": "'self' data: https:",
            "font-src": "'self'",
            "connect-src": "'self'",
            "media-src": "'self'",
            "object-src": "'none'",
            "child-src": "'none'",
            "frame-ancestors": "'none'",
            "form-action": "'self'",
            "base-uri": "'self'",
            "manifest-src": "'self'",
        }

    def build_csp_header(self) -> str:
        """Build CSP header value from policy."""
        return "; ".join(f"{k} {v}" for k, v in self.csp_policy.items())


def setup_security_middleware(
    app: FastAPI, csp_policy: Optional[Dict[str, str]] = None
):
    """Setup security middleware for FastAPI application."""
    app.add_middleware(SecurityHeadersMiddleware, csp_policy=csp_policy)
