from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    redis_url: str
    log_level: str = "INFO"
