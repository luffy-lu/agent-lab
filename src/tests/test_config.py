import pytest
from pydantic import ValidationError

from src.config import Settings


def test_defaults():
    s = Settings(api_key="test-key")
    assert s.model == "deepseek-flash"
    assert s.base_url == "https://api.deepseek.com"


def test_env_override(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_MODEL", "test-model")
    s = Settings(api_key="test-key")
    assert s.model == "test-model"


def test_missing_key(monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)