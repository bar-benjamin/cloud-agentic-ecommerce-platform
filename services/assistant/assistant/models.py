"""The model behind the agent, and the one switch between local and Bedrock.

Nothing outside this file knows which provider is used.
"""

from langchain_aws import ChatBedrockConverse
from langchain_core.language_models import BaseChatModel
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

from assistant.config import Settings

_TIMEOUT_SECONDS = 100
# Answers are short. A small model sometimes repeats itself, and this ends it.
_MAX_TOKENS = 400
# The local model speaks OpenAI's protocol, which has a field for a key. Nobody checks it.
_NO_KEY = SecretStr("local")


def create_chat_model(settings: Settings) -> BaseChatModel:
    if settings.model_provider == "bedrock":
        return ChatBedrockConverse(
            model_id=settings.chat_model,
            region_name=settings.aws_region,
            temperature=0,
            max_tokens=_MAX_TOKENS,
        )
    return ChatOpenAI(
        model=settings.chat_model,
        base_url=settings.local_model_url,
        api_key=_NO_KEY,
        temperature=0,
        max_tokens=_MAX_TOKENS,
        stream_usage=True,
        timeout=_TIMEOUT_SECONDS,
        max_retries=1,
        extra_body={"chat_template_kwargs": {"enable_thinking": False}},
    )
