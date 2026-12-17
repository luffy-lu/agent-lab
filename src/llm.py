from openai import OpenAI

from src.config import settings

client = OpenAI(
    api_key=settings.api_key.get_secret_value(),
    base_url=settings.base_url,
    timeout=settings.timeout,
)