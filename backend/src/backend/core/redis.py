from redis import Redis
from redis.backoff import NoBackoff
from redis.retry import Retry

from backend.core.config import Settings


def create_redis_client(settings: Settings) -> Redis:
    timeout = settings.dependency_timeout_seconds
    return Redis.from_url(
        settings.redis_url,
        socket_connect_timeout=timeout,
        socket_timeout=timeout,
        retry=Retry(NoBackoff(), 0),
    )
