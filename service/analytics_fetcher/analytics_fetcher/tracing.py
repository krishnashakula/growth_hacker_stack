import os
from typing import Optional

from fastapi import FastAPI
from opentelemetry import context, trace
from opentelemetry.baggage.propagation import W3CBaggagePropagator
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import (
    OTLPSpanExporter,
)
from opentelemetry.instrumentation.aiohttp_client import (
    AioHttpClientInstrumentor,
)
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.redis import RedisInstrumentor
from opentelemetry.instrumentation.requests import RequestsInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import Status, StatusCode
from opentelemetry.trace.propagation.tracecontext import (
    TraceContextTextMapPropagator,
)


def setup_tracing(
    app: Optional[FastAPI] = None, service_name: str = "analytics_fetcher"
):
    """Setup OpenTelemetry tracing."""
    # Create resource
    resource = Resource.create(
        {
            "service.name": service_name,
            "service.namespace": "analytics",
            "service.version": "1.0.0",
            "deployment.environment": os.getenv(
                "DEPLOYMENT_ENV", "production"
            ),
        }
    )

    # Create TracerProvider
    provider = TracerProvider(resource=resource)
    trace.set_tracer_provider(provider)

    # OTLP (OpenTelemetry Protocol) exporter, which Jaeger accepts natively.
    # Without OTLP_ENDPOINT it uses the standard OTEL_EXPORTER_OTLP_ENDPOINT.
    otlp_exporter = OTLPSpanExporter(
        endpoint=os.getenv("OTLP_ENDPOINT"),
        insecure=os.getenv("OTLP_INSECURE", "true").lower() == "true",
    )
    provider.add_span_processor(BatchSpanProcessor(otlp_exporter))

    # Setup automatic instrumentation
    if app:
        FastAPIInstrumentor.instrument_app(app)
    RedisInstrumentor().instrument()
    AioHttpClientInstrumentor().instrument()
    RequestsInstrumentor().instrument()

    return trace.get_tracer(__name__)


class TracingContextManager:
    """Context manager for tracing operations."""

    def __init__(
        self,
        tracer: trace.Tracer,
        span_name: str,
        attributes: Optional[dict] = None,
    ):
        self.tracer = tracer
        self.span_name = span_name
        self.attributes = attributes or {}
        self.span = None
        self._token = None

    async def __aenter__(self):
        """Start a new span and make it the current one."""
        self.span = self.tracer.start_span(self.span_name)
        for key, value in self.attributes.items():
            self.span.set_attribute(key, value)
        self._token = context.attach(trace.set_span_in_context(self.span))
        return self.span

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """End the span."""
        context.detach(self._token)
        if exc_val:
            self.span.set_status(Status(StatusCode.ERROR))
            self.span.record_exception(exc_val)
        self.span.end()


def inject_trace_context(headers: dict):
    """Inject trace context into headers."""
    TraceContextTextMapPropagator().inject(headers)
    W3CBaggagePropagator().inject(headers)
    return headers


def extract_trace_context(headers: dict) -> context.Context:
    """Extract trace context from headers."""
    ctx = TraceContextTextMapPropagator().extract(headers)
    return W3CBaggagePropagator().extract(headers, context=ctx)
