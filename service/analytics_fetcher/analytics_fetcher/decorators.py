"""Decorators for Redis caching and other functionality."""
import functools
import json
import logging
from typing import Any, Callable, Optional, TypeVar, Union, cast, Protocol, Generic
from types import FunctionType
from collections.abc import Awaitable

from .cache import CacheService

T = TypeVar('T', covariant=True)
CacheKey = str | int | float | bool

class AsyncCacheable(Protocol[T]):
    """Protocol for cacheable async functions."""
    async def __call__(
        self,
        cache_service: CacheService,
        logger: logging.Logger,
        /, 
        *args: Any, 
        **kwargs: Any
    ) -> T: ...

def redis_cache(
    ttl: Optional[int] = None,
    key_prefix: str = '',
    key_fields: tuple = (),
    cache_null: bool = False
) -> Callable[[AsyncCacheable[T]], AsyncCacheable[T]]:
    """Redis caching decorator.
    
    Args:
        ttl: Time to live in seconds
        key_prefix: Prefix for cache key
        key_fields: Fields from args/kwargs to use in cache key
        cache_null: Whether to cache None results
    """
    def decorator(
        func: Callable[Concatenate[P, CacheService, logging.Logger], Awaitable[T]]
    ) -> Callable[Concatenate[P, CacheService, logging.Logger], Awaitable[T]]:
        @functools.wraps(func)
        async def wrapper(
            cache_service: CacheService,
            logger: logging.Logger,
            *args: P.args,
            **kwargs: P.kwargs
        ) -> T:
            try:
                # Generate cache key
                key_parts = [key_prefix or func.__name__]
                
                # Add specified fields from args/kwargs
                for field in key_fields:
                    if field in kwargs:
                        key_parts.append(str(kwargs[field]))
                    elif len(args) > 0:
                        key_parts.append(str(args[0]))
                        
                cache_key = ':'.join(key_parts)

                # Try to get from cache first
                cached_value = await cache_service.get(cache_key)
                if cached_value is not None:
                    logger.debug(f"Cache hit for key: {cache_key}")
                    return cast(T, cached_value)

                # Execute function if not in cache
                result = await func(cache_service, logger, *args, **kwargs)
                
                # Don't cache None results unless specified
                if result is None and not cache_null:
                    return result
                    
                # Store in cache
                await cache_service.set(
                    cache_key,
                    result,
                    expires=ttl
                )
                logger.debug(f"Cached result for key: {cache_key}")
                
                return result
                
            except Exception as e:
                logger.error(f"Cache error for {func.__name__}: {e}")
                return await func(cache_service, logger, *args, **kwargs)
                
        return wrapper
    return decorator

def redis_rate_limit(
    limit: int,
    window: int,
    key_field: Optional[str] = None
) -> Callable[[Callable[Concatenate[P, CacheService, logging.Logger], Awaitable[T]]], 
             Callable[Concatenate[P, CacheService, logging.Logger], Awaitable[T]]]:
    """Redis-based rate limiting decorator.
    
    Args:
        limit: Maximum requests per window
        window: Time window in seconds
        key_field: Field from args/kwargs to use in rate limit key
    """
    def decorator(
        func: Callable[Concatenate[P, CacheService, logging.Logger], Awaitable[T]]
    ) -> Callable[Concatenate[P, CacheService, logging.Logger], Awaitable[T]]:
        @functools.wraps(func)
        async def wrapper(
            cache_service: CacheService,
            logger: logging.Logger,
            *args: P.args,
            **kwargs: P.kwargs
        ) -> T:
            try:
                # Generate rate limit key
                key_parts = [f"ratelimit:{func.__name__}"]
                
                if key_field:
                    key_value = kwargs.get(key_field) or args[0] if args else None
                    if key_value is not None:
                        key_parts.append(str(key_value))
                    
                rate_key = ':'.join(key_parts)

                # Check current count
                current = await cache_service.get(rate_key) or 0
                if not isinstance(current, int):
                    current = int(current)
                    
                if current >= limit:
                    logger.warning(f"Rate limit exceeded for {rate_key}")
                    raise Exception("Rate limit exceeded")

                # Increment counter
                await cache_service.increment(rate_key)
                
                # Set expiry if new key
                if current == 0:
                    await cache_service.set(rate_key, 1, expires=window)

                return await func(cache_service, logger, *args, **kwargs)
                
            except Exception as e:
                logger.error(f"Rate limit error for {func.__name__}: {e}")
                raise
                
        return wrapper
    return decorator