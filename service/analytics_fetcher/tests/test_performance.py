import time
from unittest.mock import AsyncMock

import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)
from prometheus_client import REGISTRY

from ..analytics_fetcher import tracing
from ..analytics_fetcher.monitoring import (
    Alert,
    AlertManager,
    AlertSeverity,
    MetricsCollector,
    PerformanceMonitor,
)
from ..analytics_fetcher.tracing import TracingContextManager


class TestPerformanceMonitor:
    """Test performance monitoring implementation."""

    @pytest.fixture
    def performance_monitor(self):
        """Create performance monitor fixture."""
        return PerformanceMonitor()

    @pytest.mark.asyncio
    async def test_operation_timing(self, performance_monitor):
        """Test operation timing."""
        operation = "test_operation"

        # Test single operation
        start_time = await performance_monitor.start_operation(operation)
        time.sleep(0.1)  # Simulate work
        duration = await performance_monitor.end_operation(
            operation, start_time
        )

        assert duration >= 0.1

        # Get stats
        stats = performance_monitor.get_operation_stats(operation)
        assert stats["count"] == 1
        assert stats["min"] >= 0.1
        assert stats["max"] >= 0.1
        assert stats["avg"] >= 0.1

    def test_system_metrics(self, performance_monitor):
        """Test system metrics collection."""
        metrics = performance_monitor.get_system_metrics()

        assert "memory_usage_bytes" in metrics
        assert "cpu_percent" in metrics
        assert "thread_count" in metrics
        assert "uptime_seconds" in metrics
        assert metrics["memory_usage_bytes"] > 0
        assert isinstance(metrics["cpu_percent"], float)


class TestMetricsCollector:
    """Test metrics collector implementation."""

    @pytest.fixture
    def metrics_collector(self):
        """Create metrics collector fixture."""
        return MetricsCollector(service_name="test_service")

    @pytest.mark.asyncio
    async def test_request_metrics(self, metrics_collector):
        """Test request metrics recording."""
        await metrics_collector.record_request("/test", "success")

        # Get metric value
        metric = REGISTRY.get_sample_value(
            "analytics_fetcher_requests_total",
            {
                "endpoint": "/test",
                "status": "success",
                "service": "test_service",
            },
        )
        assert metric == 1.0

    @pytest.mark.asyncio
    async def test_error_metrics(self, metrics_collector):
        """Test error metrics recording."""
        await metrics_collector.record_error("test_error")

        metric = REGISTRY.get_sample_value(
            "analytics_fetcher_errors_total",
            {"type": "test_error", "service": "test_service"},
        )
        assert metric == 1.0

    def test_performance_metrics(self, metrics_collector):
        """Test performance metrics recording."""
        metrics_collector.set_memory_usage(1024 * 1024)  # 1MB
        metrics_collector.set_cpu_usage(50.0)

        memory_metric = REGISTRY.get_sample_value(
            "analytics_fetcher_memory_bytes", {"service": "test_service"}
        )
        cpu_metric = REGISTRY.get_sample_value(
            "analytics_fetcher_cpu_percent", {"service": "test_service"}
        )

        assert memory_metric == 1024 * 1024
        assert cpu_metric == 50.0


@pytest.mark.asyncio
class TestAlertManager:
    """Test alert manager implementation."""

    @pytest.fixture
    def redis_mock(self):
        """Create Redis mock."""
        redis_mock = AsyncMock()
        redis_mock.hset = AsyncMock(return_value=1)
        redis_mock.hgetall = AsyncMock(return_value={})
        redis_mock.get = AsyncMock(return_value=None)
        redis_mock.setex = AsyncMock(return_value=1)
        redis_mock.exists = AsyncMock(return_value=False)
        redis_mock.delete = AsyncMock(return_value=1)
        return redis_mock

    @pytest.fixture
    def alert_manager(self, redis_mock):
        """Create alert manager fixture."""
        return AlertManager(redis_mock)

    async def test_alert_triggering(self, alert_manager):
        """Test alert triggering."""
        alert_id = "high_memory"
        metrics = {"memory_usage_percent": 90}

        # Add test alert
        alert_manager.add_alert(
            Alert(
                id=alert_id,
                name="High Memory Usage",
                description="Memory usage is too high",
                severity=AlertSeverity.WARNING,
                condition=lambda m: m["memory_usage_percent"] > 80,
                threshold=80,
                notification_channels=["email"],
            )
        )

        # Check alerts
        await alert_manager.check_alerts(metrics)

        # Verify alert was triggered (the default alerts are checked as well)
        stored = [c.args[0] for c in alert_manager.redis.setex.mock_calls]
        assert stored.count(f"alert:{alert_id}") == 1

    async def test_alert_clearing(self, alert_manager):
        """Test alert clearing."""
        alert_id = "high_memory"
        metrics = {"memory_usage_percent": 70}

        # Add test alert
        alert_manager.add_alert(
            Alert(
                id=alert_id,
                name="High Memory Usage",
                description="Memory usage is too high",
                severity=AlertSeverity.WARNING,
                condition=lambda m: m["memory_usage_percent"] > 80,
                threshold=80,
                notification_channels=["email"],
            )
        )

        # Set alert as active
        alert_manager.redis.exists.return_value = True

        # Check alerts
        await alert_manager.check_alerts(metrics)

        # Verify alert was cleared (the default alerts are checked as well)
        cleared = [c.args[0] for c in alert_manager.redis.delete.mock_calls]
        assert cleared.count(f"alert:{alert_id}") == 1


@pytest.mark.asyncio
class TestTracing:
    """Test distributed tracing implementation."""

    @pytest.fixture
    def tracer(self, monkeypatch):
        """Create tracer fixture that keeps its spans in memory."""
        monkeypatch.setattr(
            tracing, "OTLPSpanExporter", lambda **_: InMemorySpanExporter()
        )
        return tracing.setup_tracing(service_name="test_service")

    async def test_trace_context(self, tracer):
        """Test trace context management."""
        async with TracingContextManager(
            tracer, "test_operation", {"test_key": "test_value"}
        ) as span:
            assert span is not None
            assert span.is_recording()

            # Test attributes
            assert span.get_span_context().trace_id != 0
            assert span.get_span_context().span_id != 0

    async def test_nested_spans(self, tracer):
        """Test nested span creation."""
        async with TracingContextManager(
            tracer, "parent_operation"
        ) as parent_span:
            assert parent_span is not None

            async with TracingContextManager(
                tracer, "child_operation"
            ) as child_span:
                assert child_span is not None

                # Verify parent-child relationship
                assert (
                    child_span.parent.span_id
                    == parent_span.get_span_context().span_id
                )

    async def test_error_handling(self, tracer):
        """Test error handling in spans."""
        with pytest.raises(ValueError):
            async with TracingContextManager(tracer, "error_operation"):
                raise ValueError("Test error")

        # Verify span was marked as error
        span = trace.get_current_span()
        assert not span.is_recording()  # Span should be ended


@pytest.mark.asyncio
async def test_load_test():
    """Load test for performance validation."""
    # Own label: the metrics are shared by every collector in the process
    metrics_collector = MetricsCollector(service_name="load_test_service")
    performance_monitor = PerformanceMonitor()

    # Simulate high load
    for _ in range(1000):
        start_time = await performance_monitor.start_operation(
            "test_operation"
        )

        # Simulate work
        await metrics_collector.record_request("/test", "success")
        metrics_collector.set_active_connections(100)
        metrics_collector.set_queue_size(50)

        await performance_monitor.end_operation("test_operation", start_time)

    # Verify metrics
    stats = performance_monitor.get_operation_stats("test_operation")
    assert stats["count"] == 1000
    assert stats["avg"] < 0.1  # Average operation should be fast

    # Verify Prometheus metrics
    requests_metric = REGISTRY.get_sample_value(
        "analytics_fetcher_requests_total",
        {
            "endpoint": "/test",
            "status": "success",
            "service": "load_test_service",
        },
    )
    assert requests_metric == 1000
