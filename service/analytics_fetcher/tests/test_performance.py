import pytest
import asyncio
import time
from unittest.mock import Mock, AsyncMock, patch
from ..monitoring import MetricsCollector, AlertManager, DashboardManager, PerformanceMonitor
from ..tracing import setup_tracing, TracingContextManager
from opentelemetry import trace
from prometheus_client import REGISTRY


class TestPerformanceMonitor:
    """Test performance monitoring implementation."""
    
    @pytest.fixture
    def performance_monitor(self):
        """Create performance monitor fixture."""
        return PerformanceMonitor()
    
    def test_operation_timing(self, performance_monitor):
        """Test operation timing."""
        operation = "test_operation"
        
        # Test single operation
        start_time = performance_monitor.start_operation(operation)
        time.sleep(0.1)  # Simulate work
        duration = performance_monitor.end_operation(operation, start_time)
        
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
    
    def test_request_metrics(self, metrics_collector):
        """Test request metrics recording."""
        metrics_collector.record_request("/test", "success")
        
        # Get metric value
        metric = REGISTRY.get_sample_value(
            'analytics_fetcher_requests_total',
            {'endpoint': '/test', 'status': 'success', 'service': 'test_service'}
        )
        assert metric == 1.0
    
    def test_error_metrics(self, metrics_collector):
        """Test error metrics recording."""
        metrics_collector.record_error("test_error")
        
        metric = REGISTRY.get_sample_value(
            'analytics_fetcher_errors_total',
            {'type': 'test_error', 'service': 'test_service'}
        )
        assert metric == 1.0
    
    def test_performance_metrics(self, metrics_collector):
        """Test performance metrics recording."""
        metrics_collector.set_memory_usage(1024 * 1024)  # 1MB
        metrics_collector.set_cpu_usage(50.0)
        
        memory_metric = REGISTRY.get_sample_value(
            'analytics_fetcher_memory_bytes',
            {'service': 'test_service'}
        )
        cpu_metric = REGISTRY.get_sample_value(
            'analytics_fetcher_cpu_percent',
            {'service': 'test_service'}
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
        alert_manager.add_alert(Alert(
            id=alert_id,
            name="High Memory Usage",
            description="Memory usage is too high",
            severity=AlertSeverity.WARNING,
            condition=lambda m: m["memory_usage_percent"] > 80,
            threshold=80,
            notification_channels=["email"]
        ))
        
        # Check alerts
        await alert_manager.check_alerts(metrics)
        
        # Verify alert was triggered
        alert_manager.redis.setex.assert_called_once()
    
    async def test_alert_clearing(self, alert_manager):
        """Test alert clearing."""
        alert_id = "high_memory"
        metrics = {"memory_usage_percent": 70}
        
        # Add test alert
        alert_manager.add_alert(Alert(
            id=alert_id,
            name="High Memory Usage",
            description="Memory usage is too high",
            severity=AlertSeverity.WARNING,
            condition=lambda m: m["memory_usage_percent"] > 80,
            threshold=80,
            notification_channels=["email"]
        ))
        
        # Set alert as active
        alert_manager.redis.exists.return_value = True
        
        # Check alerts
        await alert_manager.check_alerts(metrics)
        
        # Verify alert was cleared
        alert_manager.redis.delete.assert_called_once()


@pytest.mark.asyncio
class TestTracing:
    """Test distributed tracing implementation."""
    
    @pytest.fixture
    def tracer(self):
        """Create tracer fixture."""
        return setup_tracing(service_name="test_service")
    
    async def test_trace_context(self, tracer):
        """Test trace context management."""
        async with TracingContextManager(tracer, "test_operation", {"test_key": "test_value"}) as span:
            assert span is not None
            assert span.is_recording()
            
            # Test attributes
            assert span.get_span_context().trace_id != 0
            assert span.get_span_context().span_id != 0
    
    async def test_nested_spans(self, tracer):
        """Test nested span creation."""
        async with TracingContextManager(tracer, "parent_operation") as parent_span:
            assert parent_span is not None
            
            async with TracingContextManager(tracer, "child_operation") as child_span:
                assert child_span is not None
                
                # Verify parent-child relationship
                assert child_span.parent.span_id == parent_span.get_span_context().span_id
    
    async def test_error_handling(self, tracer):
        """Test error handling in spans."""
        with pytest.raises(ValueError):
            async with TracingContextManager(tracer, "error_operation"):
                raise ValueError("Test error")
        
        # Verify span was marked as error
        span = trace.get_current_span()
        assert not span.is_recording()  # Span should be ended


def test_load_test():
    """Load test for performance validation."""
    metrics_collector = MetricsCollector(service_name="test_service")
    performance_monitor = PerformanceMonitor()
    
    # Simulate high load
    for _ in range(1000):
        start_time = performance_monitor.start_operation("test_operation")
        
        # Simulate work
        metrics_collector.record_request("/test", "success")
        metrics_collector.set_active_connections(100)
        metrics_collector.set_queue_size(50)
        
        performance_monitor.end_operation("test_operation", start_time)
    
    # Verify metrics
    stats = performance_monitor.get_operation_stats("test_operation")
    assert stats["count"] == 1000
    assert stats["avg"] < 0.1  # Average operation should be fast
    
    # Verify Prometheus metrics
    requests_metric = REGISTRY.get_sample_value(
        'analytics_fetcher_requests_total',
        {'endpoint': '/test', 'status': 'success', 'service': 'test_service'}
    )
    assert requests_metric == 1000
