from typing import Literal

from shop_common.config import PostgresSettings


class Settings(PostgresSettings):
    redis_url: str
    catalog_url: str
    ordering_url: str
    toolbox_url: str

    # "local" is a small open model on this computer: free and offline. "bedrock" is the same
    # code with a model on Amazon Bedrock, and AWS charges for every request.
    model_provider: Literal["local", "bedrock"] = "local"
    local_model_url: str = "http://models:12434/engines/v1"
    chat_model: str = "ai/qwen3.5:2b"
    aws_region: str = "us-east-1"

    max_steps: int = 6
    daily_tokens_per_user: int = 100_000
