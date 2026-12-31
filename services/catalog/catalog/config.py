from shop_common.config import MessagingSettings, PostgresSettings


class Settings(PostgresSettings, MessagingSettings):
    redis_url: str
    product_cache_seconds: int = 60
