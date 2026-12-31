"""The model that turns text into vectors, and the one switch between local and Bedrock."""

import math
from dataclasses import dataclass

from langchain_aws import BedrockEmbeddings
from langchain_core.embeddings import Embeddings
from langchain_openai import OpenAIEmbeddings
from pydantic import SecretStr

from toolbox.config import Settings

DIMENSIONS = 512
_TIMEOUT_SECONDS = 100
# The local model speaks OpenAI's protocol, which has a field for a key. Nobody checks it.
_NO_KEY = SecretStr("local")


@dataclass(frozen=True, slots=True)
class Embedder:
    """Turns text into vectors of one size, whichever model does the work."""

    name: str
    embeddings: Embeddings
    document_prefix: str = ""
    query_prefix: str = ""

    async def documents(self, texts: list[str]) -> list[list[float]]:
        prefixed = [self.document_prefix + text for text in texts]
        return [_shorten(vector) for vector in await self.embeddings.aembed_documents(prefixed)]

    async def query(self, text: str) -> list[float]:
        return _shorten(await self.embeddings.aembed_query(self.query_prefix + text))


def create_embedder(settings: Settings) -> Embedder:
    if settings.model_provider == "bedrock":
        titan = BedrockEmbeddings(
            model_id=settings.embedding_model,
            region_name=settings.aws_region,
            model_kwargs={"dimensions": DIMENSIONS, "normalize": True},
        )
        return Embedder(settings.embedding_model, titan)
    gemma = OpenAIEmbeddings(
        model=settings.embedding_model,
        openai_api_base=settings.local_model_url,
        openai_api_key=_NO_KEY,
        check_embedding_ctx_length=False,
        request_timeout=_TIMEOUT_SECONDS,
        max_retries=1,
    )
    # EmbeddingGemma was trained with these prefixes and finds less without them.
    return Embedder(
        settings.embedding_model,
        gemma,
        document_prefix="title: none | text: ",
        query_prefix="task: search result | query: ",
    )


def _shorten(vector: list[float]) -> list[float]:
    """Keeps the first numbers and scales the vector back to length 1.

    Both models put the most important information first, so little is lost.
    """
    kept = vector[:DIMENSIONS]
    length = math.sqrt(sum(number * number for number in kept))
    return [number / length for number in kept]
