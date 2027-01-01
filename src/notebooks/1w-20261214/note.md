# D3 笔记：Pydantic Settings 配置（.env 加载、类型校验与 SecretStr）

## 一句话

把散落在代码里的 API Key、模型名、base_url 收进一个 `Settings` 类：`pydantic-settings` 从 `.env`/环境变量读值并在**启动时**类型校验（fail-fast），`SecretStr` 保证密钥打印不泄密，`BaseModel` + `Field` 让请求参数进接口前就被拦住——你在 Java 里用 `@Valid` 做的事。

## 配置加载全景

```text
.env（DEEPSEEK_API_KEY=sk-xxx）────────┐
环境变量 DEEPSEEK_MODEL=deepseek-v4-pro ──┼──> Settings(BaseSettings)
init kwargs Settings(api_key="x") ────────┘      │ 校验失败 → import 时就报错，服务起不来
                                                 ▼
                                    settings（模块级单例，全仓共享）
                                      ├─> src/llm.py：AsyncOpenAI(api_key=settings.api_key.get_secret_value(), ...)
                                      └─> src/api/main.py：model=settings.model / temperature=settings.temperature
```

## 流程图（Mermaid）

```mermaid
flowchart TD
    A[".env 文件<br/>DEEPSEEK_API_KEY / MODEL / TEMPERATURE / TIMEOUT"] --> C["Settings(BaseSettings)<br/>model_config: env_file=.env, env_prefix=DEEPSEEK_<br/>case_sensitive=False, extra=ignore"]
    B["环境变量 DEEPSEEK_*<br/>（优先级高于 .env）"] --> C
    K["init kwargs<br/>Settings(api_key='test-key')<br/>（优先级最高）"] --> C
    C --> D{"类型/必填校验<br/>api_key 缺失 → ValidationError"}
    D -- 失败 --> E["import 即抛错<br/>fail-fast，服务起不来"]
    D -- 通过 --> F["settings 单例"]
    F --> G["src/llm.py<br/>AsyncOpenAI(get_secret_value(), base_url, timeout)"]
    F --> H["main.py 各接口<br/>model=settings.model<br/>temperature=settings.temperature"]

    subgraph req[请求侧 BaseModel 校验（进接口前）]
        R1["POST /chat {} → 422<br/>loc=['body','message'] type=missing"]
        R2["POST /chat {message:''} → 422<br/>type=string_too_short"]
        R3["POST /echo meta.tags 类型错 → 422<br/>loc=['body','meta','tags']"]
    end
```

## 流程图（纯文本）

```
读取：.env / 环境变量 / init kwargs ──> Settings()（模块 import 时执行一次）
        env_prefix="DEEPSEEK_"：字段 api_key ← DEEPSEEK_API_KEY
        校验失败（缺 Key）→ ValidationError → 进程起不来（fail-fast）

使用：settings.model / settings.temperature 直接读属性（属性名是字段名，小写）
      settings.api_key 是 SecretStr → 打印 ********** → .get_secret_value() 才是明文

请求：POST /chat、/echo 的 body 先过 BaseModel → 不合法直接 422，
      detail[0].loc 是"一路到字段的路径"，嵌套时是 ["body","meta","tags"]
```

## 概念表

| 概念 | 作用 | 本课落点 |
|---|---|---|
| `BaseSettings` | 从环境变量 / `.env` 读配置，自动类型校验 | `src/config.py` 的 `Settings` |
| `SettingsConfigDict` | 配置文件位置、大小写、前缀、多余变量 | `env_file=".env"`、`env_prefix="DEEPSEEK_"`、`extra="ignore"` |
| `SecretStr` | 打印 `**********`，`.get_secret_value()` 才拿明文 | `api_key: SecretStr` |
| `BaseModel` | 运行时类型校验和序列化（Python 原生注解不校验） | `ChatRequest` / `EchoRequest` / `EchoMeta` |
| `Field(...)` | 字段约束：`min_length`、`max_length`、默认值 | `message: 1..2000`、`text: 1..200` |
| `response_model` | 过滤多余字段，把响应结构写进 `/docs` | `/chat` → `ChatResponse{reply}` |

## 关键代码：Settings 单例

```python
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,          # 环境变量匹配不区分大小写
        env_prefix="DEEPSEEK_",        # api_key ← DEEPSEEK_API_KEY
        extra="ignore",                # .env 里多出来的键不报错
    )

    api_key: SecretStr                # 必填：没有就 ValidationError
    base_url: str = "https://api.deepseek.com"
    model: str = "deepseek-flash"
    temperature: float = 0.1
    timeout: float = 30.0


settings = Settings()                 # import 时执行：fail-fast
```

- **优先级**：`init kwargs` > 环境变量 > `.env` > 字段默认值；
- `Settings()` 在 import 时跑，Key 缺失直接报错——配置错误从"第一个请求失败"提前到"服务起不来"；
- 环境变量匹配不区分大小写，但 **`settings.api_key` 属性访问区分大小写**。

## 关键代码：SecretStr 的正确取值

```python
# src/llm.py —— 唯一一处拿明文
client = AsyncOpenAI(
    api_key=settings.api_key.get_secret_value(),   # 必须解包
    base_url=settings.base_url,
    timeout=settings.timeout,
)
```

```python
# 错误：把 SecretStr 对象直接传给 SDK → API 收到字面量 "**********" → 401 invalid
# client = AsyncOpenAI(api_key=settings.api_key, ...)
```

| | `str(settings.api_key)` | `settings.api_key.get_secret_value()` |
|---|---|---|
| 得到 | `**********` | `sk-...` 明文 |
| 用途 | 日志、打印、报错展示 | 传给 OpenAI SDK / 发起真实请求 |

## 请求校验：422 与 `loc`

`POST /chat`、`POST /echo` 的 body 先过 `BaseModel`，不合法直接 422：

| 场景 | `loc` | `type` |
|---|---|---|
| 缺字段 `{}` | `["body", "message"]` | `missing` |
| 空串 `{"message":""}` | `["body", "message"]` | `string_too_short` |
| 嵌套类型错 `meta.tags` 给字符串 | `["body", "meta", "tags"]` | `list_type` 等 |

`loc` 是"一路到字段的路径"——这是 Pydantic 和 Java `BindingResult` 最直观的差别：错误精确到嵌套字段，前端可直接标红。

## 对照表：Python 校验 vs Java `@Valid`

| | Java `@Valid` + `BindingResult` | Pydantic（FastAPI） |
|---|---|---|
| 声明 | 注解 + `@NotNull`/`@Size` | 类型注解 + `Field(min_length=...)` |
| 触发点 | 进 Controller 前 | 进路径函数前，自动生成 422 |
| 错误结构 | `FieldError` 集合 | `detail[].loc/type/msg`，路径可嵌套 |
| 响应文档 | 手写 Swagger 注解 | `response_model` 直接进 `/docs` |
| 配置读取 | `@Value`/`@ConfigurationProperties` | `BaseSettings`（本课） |

## 局限 / 坑

1. **改 `.env` 不生效**：uvicorn `--reload` 只监听 `.py`，改完必须手动重启；
2. **传 `SecretStr` 本体给 SDK** → 401，报 `Your api key: ******** is invalid`——必须 `.get_secret_value()`，或统一从 `src/llm.py` 导入 client；
3. **属性名 ≠ 环境变量名**：字段是 `api_key`，环境变量是 `DEEPSEEK_API_KEY`；`settings.API_KEY` 会 `AttributeError`；
4. **`extra="ignore"` 不是默认行为**：没有它，`.env` 里多一个键就 `Extra inputs are not permitted`；
5. **`.env` 别进 git**：`git check-ignore -v .env` 核对；已误 add 用 `git rm --cached .env`；`.env.example` 只放占位值；
6. **校验只管格式不管真假**：`message` 有 1..2000 字符约束，但内容是否有效仍靠模型——这与 D5 "没人管真假" 是同一边界。

## 位置与接口

```text
D2 FastAPI + SSE（配置还是硬编码）
        ↓
D3 今天：Settings 收编配置（.env + SecretStr + fail-fast）
        + BaseModel 拦请求（422 / loc / response_model）
        ↓ 客户端参数已从 settings 取
D4 async：src/llm.py 换 AsyncOpenAI，调用全部 await
```

一句话：**配置的三类硬编码（Key、模型名、base_url）收进 `Settings`，`.env`/环境变量在 import 时就校验、缺 Key 起不来；`SecretStr` 让密钥打印是星号、取值必须 `.get_secret_value()`；`BaseModel`+`Field` 把 422 和 `loc` 路径变成进接口前的第一道闸。**
