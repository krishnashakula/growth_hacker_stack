"""Real-time performance monitoring and optimization."""
import asyncio
import logging
import json
import time
from typing import Dict, List, Optional, Set, Any
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from collections import defaultdict

from .cache import CacheService
from .settings import AnalyticsSettings

@dataclass
class PerformanceMetric:
    """Performance metric data."""
    name: str
    value: float
    timestamp: int
    metadata: Dict[str, Any] = field(default_factory=dict)

class RealTimePerformanceMonitor:
    """Real-time performance monitoring using Redis."""

    def __init__(
        self,
        cache: CacheService,
        settings: AnalyticsSettings,
        logger: logging.Logger,
        max_samples: int = 1000,
        cleanup_interval: int = 3600  # 1 hour
    ):
        self.cache = cache
        self.settings = settings
        self.logger = logger
        self.max_samples = max_samples
        self.cleanup_interval = cleanup_interval
        self._active = False
        
    async def start(self):
        """Start monitoring."""
        self._active = True
        asyncio.create_task(self._cleanup_old_metrics())
        self.logger.info("Real-time performance monitoring started")
        
    async def stop(self):
        """Stop monitoring."""
        self._active = False
        self.logger.info("Real-time performance monitoring stopped")
        
    async def record_timing(
        self,
        operation: str,
        duration: float,
        metadata: Optional[Dict[str, Any]] = None
    ):
        """Record operation timing.
        
        Args:
            operation: Name of operation measured
            duration: Duration in seconds
            metadata: Optional metadata about the operation
        """
        try:
            timestamp = int(time.time())
            metric = PerformanceMetric(
                name=operation,
                value=duration,
                timestamp=timestamp,
                metadata=metadata or {}
            )
            
            # Store in Redis
            key = f"perf:timing:{operation}:{timestamp}"
            await self.cache.setex(
                key,
                3600,  # 1 hour TTL
                json.dumps(metric.__dict__)
            )
            
            # Update operation stats
            stats_key = f"perf:stats:{operation}"
            pipe = self.cache.pipeline()
            pipe.hincrby(stats_key, "count", 1)
            pipe.hincrbyfloat(stats_key, "total_time", duration)
            
            if duration > float(await self.cache.hget(stats_key, "max") or 0):
                pipe.hset(stats_key, "max", duration)
                
            if duration < float(await self.cache.hget(stats_key, "min") or float("inf")):
                pipe.hset(stats_key, "min", duration)
                
            await pipe.execute()
            
            # Update global operation list
            await self.cache.sadd("perf:operations", operation)
            
        except Exception as e:
            self.logger.error(f"Failed to record timing: {e}")
            
    async def get_operation_stats(
        self,
        operation: str,
        window: int = 300  # 5 minutes
    ) -> Dict[str, float]:
        """Get statistics for an operation.
        
        Args:
            operation: Operation name
            window: Time window in seconds
        """
        try:
            stats_key = f"perf:stats:{operation}"
            base_stats = await self.cache.hgetall(stats_key) or {}
            
            # Convert stats to float
            stats = {
                k: float(v)
                for k, v in base_stats.items()
            }
            
            # Calculate recent stats
            cutoff = int(time.time()) - window
            pattern = f"perf:timing:{operation}:*"
            recent_values = []
            
            async for key in self.cache.scan_iter(match=pattern):
                try:
                    raw_data = await self.cache.get(key)
                    if raw_data:
                        data = json.loads(raw_data)
                        if data["timestamp"] >= cutoff:
                            recent_values.append(data["value"])
                except Exception:
                    continue
                    
            if recent_values:
                recent_values.sort()
                window_stats = {
                    "recent_count": len(recent_values),
                    "recent_avg": sum(recent_values) / len(recent_values),
                    "recent_min": recent_values[0],
                    "recent_max": recent_values[-1],
                    "recent_p95": recent_values[int(len(recent_values) * 0.95)],
                    "recent_p99": recent_values[int(len(recent_values) * 0.99)]
                }
                stats.update(window_stats)
                
            return stats
            
        except Exception as e:
            self.logger.error(f"Failed to get operation stats: {e}")
            return {}
            
    async def get_slow_operations(
        self,
        threshold: float = 1.0,  # 1 second
        window: int = 300  # 5 minutes
    ) -> List[Dict[str, Any]]:
        """Get list of slow operations.
        
        Args:
            threshold: Time threshold in seconds
            window: Time window in seconds
        """
        try:
            cutoff = int(time.time()) - window
            operations = await self.cache.smembers("perf:operations")
            
            slow_ops = []
            for op in operations:
                pattern = f"perf:timing:{op}:*"
                slow_count = 0
                total_count = 0
                
                async for key in self.cache.scan_iter(match=pattern):
                    try:
                        raw_data = await self.cache.get(key)
                        if raw_data:
                            data = json.loads(raw_data)
                            if data["timestamp"] >= cutoff:
                                total_count += 1
                                if data["value"] >= threshold:
                                    slow_count += 1
                    except Exception:
                        continue
                        
                if slow_count > 0:
                    stats = await self.get_operation_stats(op, window)
                    slow_ops.append({
                        "operation": op,
                        "slow_count": slow_count,
                        "total_count": total_count,
                        "slow_percentage": (slow_count / total_count) * 100,
                        "stats": stats
                    })
                    
            return sorted(
                slow_ops,
                key=lambda x: x["slow_percentage"],
                reverse=True
            )
            
        except Exception as e:
            self.logger.error(f"Failed to get slow operations: {e}")
            return []
            
    async def get_hotspots(
        self,
        window: int = 300  # 5 minutes
    ) -> List[Dict[str, Any]]:
        """Get performance hotspots.
        
        Args:
            window: Time window in seconds
        """
        try:
            cutoff = int(time.time()) - window
            operations = await self.cache.smembers("perf:operations")
            
            hotspots = []
            for op in operations:
                pattern = f"perf:timing:{op}:*"
                durations = defaultdict(list)
                
                async for key in self.cache.scan_iter(match=pattern):
                    try:
                        raw_data = await self.cache.get(key)
                        if raw_data:
                            data = json.loads(raw_data)
                            if data["timestamp"] >= cutoff:
                                for k, v in data.get("metadata", {}).items():
                                    durations[k].append((v, data["value"]))
                    except Exception:
                        continue
                        
                # Analyze correlations
                correlations = {}
                for key, values in durations.items():
                    if len(values) >= 10:  # Need enough samples
                        avg_by_value = defaultdict(list)
                        for val, dur in values:
                            avg_by_value[val].append(dur)
                            
                        # Calculate average duration for each value
                        avgs = {
                            k: sum(v) / len(v)
                            for k, v in avg_by_value.items()
                        }
                        
                        # If significant variation in averages
                        if avgs:
                            max_avg = max(avgs.values())
                            min_avg = min(avgs.values())
                            if max_avg > min_avg * 1.5:  # 50% variation
                                correlations[key] = {
                                    "value_counts": {
                                        k: len(v)
                                        for k, v in avg_by_value.items()
                                    },
                                    "value_averages": avgs
                                }
                                
                if correlations:
                    hotspots.append({
                        "operation": op,
                        "correlations": correlations,
                        "stats": await self.get_operation_stats(op, window)
                    })
                    
            return sorted(
                hotspots,
                key=lambda x: x["stats"].get("recent_avg", 0),
                reverse=True
            )
            
        except Exception as e:
            self.logger.error(f"Failed to get performance hotspots: {e}")
            return []
            
    async def _cleanup_old_metrics(self):
        """Clean up old metrics periodically."""
        try:
            while self._active:
                # Get cutoff timestamp
                cutoff = int(time.time()) - self.cleanup_interval
                
                # Find old keys
                pattern = "perf:timing:*"
                async for key in self.cache.scan_iter(match=pattern):
                    try:
                        raw_data = await self.cache.get(key)
                        if raw_data:
                            data = json.loads(raw_data)
                            if data["timestamp"] < cutoff:
                                await self.cache.delete(key)
                    except Exception:
                        continue
                        
                # Sleep until next cleanup
                await asyncio.sleep(self.cleanup_interval)
