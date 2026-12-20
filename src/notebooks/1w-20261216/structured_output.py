from openai import OpenAI

from src.config import settings

client = OpenAI(
    api_key=settings.api_key.get_secret_value(),
    base_url=settings.base_url,
)

TEXT = "张三,5年 Python 后端经验，熟悉 FastAPI、Docker、LangChain。"
SYSTEM = (
    "提取这个人的姓名、技能列表、工作年限，只输出 JSON,"
    "字段名必须是 name (字符串)、skills(字符串数组)、years(整数)。"
)


def call(json_mode: bool) -> str:
    kwargs = {"response_format": {"type": "json_object"}} if json_mode else {}
    resp = client.chat.completions.create(
        model=settings.model,
        messages=[
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": TEXT},
        ],
        temperature=0,
        extra_body={"thinking": {"type": "disabled"}},
        **kwargs,
    )
    return resp.choices[0].message.content or ""


# print("=== 不开 JSON mode ===")
# print(repr(call(False)))
# print("=== 开 JSON mode ===")
# print(repr(call(True)))


import json

from pydantic import BaseModel, Field, ValidationError


class ResumeInfo(BaseModel):
    name: str = Field(..., min_length=1, max_length=50)
    skills: list[str] = Field(default_factory=list)
    years: int = Field(..., ge=0, le=60)


content = call(True)
try:
    info = ResumeInfo.model_validate(json.loads(content))
    print("解析成功:", info)
    print("转 dict:", info.model_dump())
except (json.JSONDecodeError, ValidationError) as e:
    print("解析失败:", e)
