from openai import AsyncOpenAI

from src.config import settings

client = AsyncOpenAI(
    api_key=settings.api_key.get_secret_value(),
    base_url=settings.base_url,
    timeout=settings.timeout,
)