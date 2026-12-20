import os
from typing import Optional
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.resources import Resource
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.exporter.jaeger.thrift import JaegerExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.redis import RedisInstrumentor
from opentelemetry.instrumentation.aiohttp import AioHttpClientInstrumentor
from opentelemetry.instrumentation.requests import RequestsInstrumentor
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from opentelemetry.baggage.propagation import W3CBaggagePropagator
from opentelemetry.trace import Status, StatusCode


def setup_tracing(app: Optional = None, service_name: str = "analytics_fetcher"):
    """Setup OpenTelemetry tracing."""
    # Create resource
    resource = Resource.create({
        "service.name": service_name,
        "service.namespace": "analytics",
        "service.version": "1.0.0",
        "deployment.environment": os.getenv("DEPLOYMENT_ENV", "production")
    })
    
    # Create TracerProvider
    provider = TracerProvider(resource=resource)
    trace.set_tracer_provider(provider)
    
    # Setup exporters based on configuration
    if os.getenv("TRACING_EXPORTER", "jaeger").lower() == "otlp":
        # OTLP (OpenTelemetry Protocol) exporter
        otlp_exporter = OTLPSpanExporter(
            endpoint=os.getenv("OTLP_ENDPOINT", "localhost:4317"),
            insecure=os.getenv("OTLP_INSECURE", "true").lower() == "true"
        )
        provider.add_span_processor(BatchSpanProcessor(otlp_exporter))
    else:
        # Jaeger exporter
        jaeger_exporter = JaegerExporter(
            agent_host_name=os.getenv("JAEGER_AGENT_HOST", "localhost"),
            agent_port=int(os.getenv("JAEGER_AGENT_PORT", 6831))
        )
        provider.add_span_processor(BatchSpanProcessor(jaeger_exporter))
    
    # Setup automatic instrumentation
    if app:
        FastAPIInstrumentor.instrument_app(app)
    RedisInstrumentor().instrument()
    AioHttpClientInstrumentor().instrument()
    RequestsInstrumentor().instrument()
    
    return trace.get_tracer(__name__)


class TracingContextManager:
    """Context manager for tracing operations."""
    
    def __init__(self, tracer: trace.Tracer, span_name: str, attributes: dict = None):
        self.tracer = tracer
        self.span_name = span_name
        self.attributes = attributes or {}
        self.span = None
    
    async def __aenter__(self):
        """Start a new span."""
        self.span = self.tracer.start_span(self.span_name)
        for key, value in self.attributes.items():
            self.span.set_attribute(key, value)
        return self.span
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """End the span."""
        if exc_val:
            self.span.set_status(Status(StatusCode.ERROR))
            self.span.record_exception(exc_val)
        self.span.end()


def inject_trace_context(headers: dict):
    """Inject trace context into headers."""
    ctx = trace.get_current_span().get_span_context()
    TraceContextTextMapPropagator().inject(headers)
    W3CBaggagePropagator().inject(headers)
    return headers


def extract_trace_context(headers: dict) -> trace.SpanContext:
    """Extract trace context from headers."""
    ctx = TraceContextTextMapPropagator().extract(headers)
    baggage = W3CBaggagePropagator().extract(headers)
    return ctx
