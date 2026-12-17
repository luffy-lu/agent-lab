# D3 · Pydantic 与配置（W1 周一，2h）

- 日期：12/14 周一
- 用时：2h（20:00–22:00）
- 改动：`src/config.py`、`src/llm.py`、`src/api/main.py`、`.env.example`
- 前置：D2 完成

## Why（只读）

现在代码里有三类硬编码：API Key、模型名、base_url。它们会带来三个问题：

1. **密钥进代码** → 一旦提交就泄露
2. **换模型要改代码** → 每次改动都要重新发布
3. **配置错了才发现** → 通常要等到第一个请求失败

今天用 `pydantic-settings` 把配置集中起来，并且让它在**启动时**就校验（fail-fast）；同时用 `BaseModel` 让请求参数在进入接口前就被校验（你在 Java 里用 `@Valid` 做的事）。

## What（只读）

| 概念 | 作用 |
|---|---|
| `BaseSettings` | 从环境变量 / `.env` 读取配置，自动做类型校验 |
| `SettingsConfigDict` | 配置文件位置、大小写、前缀、是否忽略多余变量 |
| `SecretStr` | 打印时显示 `**********`，需 `.get_secret_value()` 才拿到明文 |
| `BaseModel` | 运行时的类型校验和序列化（Python 原生注解不校验） |
| `Field(...)` | 给字段加约束：`min_length`、`max_length`、`ge`、`le`、默认值 |
| `response_model` | 过滤多余字段，并把响应结构写进 `/docs` |

**要点**

- 环境变量优先级：`init kwargs` > 环境变量 > `.env` > 字段默认值
- `env_prefix="DEEPSEEK_"` 后，字段 `api_key` 对应环境变量 `DEEPSEEK_API_KEY`
- `Settings()` 在 import 时执行，Key 缺失会直接报错，服务起不来
- 环境变量匹配不区分大小写，但 **`settings.api_key` 属性访问区分大小写**

## 通勤读（不占晚上 2h）

| 时段 | 读什么 | 读到能回答 |
|---|---|---|
| 上午 | [FastAPI Tutorial](https://fastapi.tiangolo.com/tutorial/)：First Steps / Path Parameters / Query Parameters | 路径参数和查询参数怎么声明？类型注解怎么变成校验？ |
| 下午 | [Hello-Agents](https://datawhalechina.github.io/hello-agents/) 第 1 章上半 | 智能体的"自主性"指什么？ |

## How

### S1（20 分钟）把配置收进 `src/config.py`

```python
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        env_prefix="DEEPSEEK_",
        extra="ignore",
    )

    api_key: SecretStr
    base_url: str = "https://api.deepseek.com"
    model: str = "deepseek-flash"
    temperature: float = 0.1
    timeout: float = 30.0


settings = Settings()
```

**预期**：

```bash
uv run python -c "from src.config import settings; print(settings.model, settings.api_key)"
# deepseek-flash **********
```

### S2（20 分钟）改 `src/llm.py` 和 `main.py` 使用 settings

`src/llm.py` 换成：

```python
from openai import OpenAI

from src.config import settings

client = OpenAI(
    api_key=settings.api_key.get_secret_value(),
    base_url=settings.base_url,
    timeout=settings.timeout,
)
```

`main.py`：

- 删掉 `model="deepseek-flash"`，改成 `model=settings.model`
- 每个调用加 `temperature=settings.temperature`（D5 抽取时会单独用 0）
- 顶部加 `from src.config import settings`

**预期**：`.env.example` 追加：

```
DEEPSEEK_TEMPERATURE=0.1
DEEPSEEK_TIMEOUT=30
```

改 `.env` 里的 `DEEPSEEK_MODEL=deepseek-v4-pro` 并重启服务，`/chat` 会换模型——**不用改一行代码**。

### S3（20 分钟）用 `BaseModel` 校验请求

给 `ChatRequest` 加约束，并演示嵌套模型（`/echo`）：

```python
class EchoMeta(BaseModel):
    source: str = Field(default="web", min_length=1, max_length=32)
    tags: list[str] = Field(default_factory=list)


class EchoRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=200)
    meta: EchoMeta | None = None


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000, description="用户问题")
```

接口签名（不用改调用逻辑）：

```python
@app.post("/echo")
def echo(req: EchoRequest):
    return {"echo": req.text, "meta": req.meta}
```

**预期**：

```bash
# 缺字段
curl -s -X POST http://127.0.0.1:8000/chat \
  -H 'Content-Type: application/json' -d '{}' -o - | python -m json.tool
# 422，detail[0].loc == ["body","message"]，type == "missing"

# 空串
curl -s -X POST http://127.0.0.1:8000/chat \
  -H 'Content-Type: application/json' -d '{"message":""}'
# 422，type == "string_too_short"
```

`loc` 是"一路到字段的路径"：嵌套模型的错误路径是 `["body","meta","tags"]`。这是 Pydantic 和 Java `BindingResult` 最直观的差别。

### S4（15 分钟）`response_model` 与 `.env` 规范

- 确认 `/chat`、`/extract` 都有 `response_model=...`；看 `/docs` 的 Response schema
- `response_model` 会把模型没声明的字段过滤掉（内部字段不泄露）
- `.env.example` 只放占位值；`.env` 已被忽略
- `git check-ignore -v .env` 核对
- 改 `.env` 后必须**手动重启**（`--reload` 只看 `.py`）

### S5（15 分钟）验证并提交

```bash
git add -A
git commit -m "D3: pydantic settings + BaseModel validation"
```

## Verify

```bash
cd ~/ai/agent-lab
uv run python -c "import src.api.main; print('ok')"
uv run python -c "from src.config import settings; print(settings.api_key)"
# **********（不能是明文）
```

服务启动后：

```bash
curl -s http://127.0.0.1:8000/health
curl -s -X POST http://127.0.0.1:8000/chat -H 'Content-Type: application/json' -d '{"message":"只回复：收到"}'
curl -s -X POST http://127.0.0.1:8000/chat -H 'Content-Type: application/json' -d '{}'
```

## Done

- [ ] `settings.api_key` 打印是 `**********`，代码里没有硬编码 Key / base_url / model
- [ ] 改 `.env` 的 `DEEPSEEK_MODEL` 后重启，模型切换，无需改代码
- [ ] `{}` 和 `{"message":""}` 都返回 422，且 `loc/type` 能读懂
- [ ] `/echo` 的嵌套 `meta` 类型错误时，`loc` 能定位到 `meta.tags`
- [ ] `/docs` 里的 schema 随模型变化
- [ ] 已 commit

## 卡住时

| 现象 | 解决 |
|---|---|
| `settings.api_key` 取不到值 | 检查 `.env` 是否在仓库根目录、键名是否为 `DEEPSEEK_API_KEY`（有前缀） |
| `ValidationError: Extra inputs are not permitted` | `extra="ignore"` |
| `AttributeError: 'Settings' object has no attribute 'API_KEY'` | 属性名是字段名 `api_key`，不是环境变量名 |
| 调 `/chat` 返回 401，报 `Your api key: ******** is invalid` | 把 `settings.api_key`（SecretStr 对象）直接传给了 OpenAI 客户端，SDK 拿到的字面量是 `**********` | 传 `settings.api_key.get_secret_value()`；或统一从 `src/llm.py` 导入 client |
| 改 `.env` 不生效 | 重启 uvicorn；`--reload` 不监听 `.env` |
| `.env` 出现在 `git status` | `.gitignore` 里 `.env` 那行没写，或文件已被 add；用 `git rm --cached .env` |
| 模型名报错 | 确认是 `deepseek-flash` 或 `deepseek-v4-pro` |
