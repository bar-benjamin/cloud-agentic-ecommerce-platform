from typing import Literal

from shop_common.config import MessagingSettings, PostgresSettings


class Settings(PostgresSettings, MessagingSettings):
    catalog_url: str
    ordering_url: str

    # "local" is a small open model on this computer, "bedrock" is one on Amazon Bedrock.
    model_provider: Literal["local", "bedrock"] = "local"
    local_model_url: str = "http://models:12434/engines/v1"
    embedding_model: str = "ai/embeddinggemma"
    aws_region: str = "us-east-1"
