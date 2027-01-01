# D3 复习：Pydantic Settings 配置与请求校验

## 一、今天解决什么问题

D2 结束时，代码里有三类硬编码：API Key、模型名、base_url。它们对应三个事故：

1. **密钥进代码** → 一旦提交就泄露；
2. **换模型要改代码** → 每次改动都要重新发布；
3. **配置错了才发现** → 通常要等到第一个请求失败。

D3 的答案是两条：用 `pydantic-settings` 把配置集中到 `Settings`，**启动时**就校验（fail-fast）；用 `BaseModel` 让请求参数在进入接口前就被校验——等价于 Java 里的 `@Valid`。改动落在 `src/config.py`、`src/llm.py`、`src/api/main.py`、`.env.example` 四处。

## 二、`Settings`：读取、前缀、优先级

```python
class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8",
        case_sensitive=False, env_prefix="DEEPSEEK_", extra="ignore",
    )
    api_key: SecretStr
    base_url: str = "https://api.deepseek.com"
    model: str = "deepseek-flash"
    temperature: float = 0.1
    timeout: float = 30.0

settings = Settings()   # import 时执行一次
```

| 要点 | 内容 |
| --- | --- |
| 前缀 | `env_prefix="DEEPSEEK_"` → 字段 `api_key` 对应环境变量 `DEEPSEEK_API_KEY` |
| 优先级 | `init kwargs` > 环境变量 > `.env` > 字段默认值 |
| fail-fast | `Settings()` 在 import 时跑，缺 Key 直接 `ValidationError`，服务起不来 |
| 大小写 | 环境变量匹配不区分大小写；**属性访问 `settings.api_key` 区分大小写** |
| 多余变量 | `extra="ignore"`：`.env` 里多出的键不报错 |

验证方式（D7 会把它变成测试）：

```bash
uv run python -c "from src.config import settings; print(settings.model, settings.api_key)"
# deepseek-flash **********
```

## 三、`SecretStr`：唯一一处拿明文

```python
# src/llm.py
client = AsyncOpenAI(
    api_key=settings.api_key.get_secret_value(),   # 明文只在这里
    base_url=settings.base_url,
    timeout=settings.timeout,
)
```

`str(settings.api_key)` 永远是 `**********`——这是故意的：日志、报错、`print` 都不会泄密。坑在于**把 `SecretStr` 对象直接传给 SDK**，API 会收到字面量星号，报 `Your api key: ******** is invalid`（401）。解法只有两个：`.get_secret_value()`，或统一从 `src/llm.py` 导入 client，不让别处碰 key。

## 四、`BaseModel` + `Field`：进接口前的 422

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

| 场景 | 状态码 | `detail[0].loc` | `type` |
| --- | --- | --- | --- |
| `POST /chat {}` | 422 | `["body", "message"]` | `missing` |
| `POST /chat {"message":""}` | 422 | `["body", "message"]` | `string_too_short` |
| `/echo` 的 `meta.tags` 给了字符串 | 422 | `["body", "meta", "tags"]` | 类型错 |

`loc` 是"一路到字段的路径"，嵌套模型会递归展开——这就是 Pydantic 比 Java `BindingResult` 更直观的地方。配套两件事：

- **`response_model=ChatResponse`**：过滤模型没声明的字段（内部字段不泄露），并把响应结构写进 `/docs`；
- **`.env` 规范**：`.env.example` 只放占位值，`git check-ignore -v .env` 核对忽略规则。

## 五、验证路径与提交

```text
1. import 冒烟：uv run python -c "import src.api.main; print('ok')"
2. SecretStr：  print(settings.api_key) → **********（不能是明文）
3. 正常请求：  POST /chat {"message":"只回复：收到"} → 200
4. 缺字段：    POST /chat {} → 422，loc/type 能读懂
5. 换模型：    改 .env 的 DEEPSEEK_MODEL → 重启 → 模型切换，不改一行代码
```

第 5 步是今天的验收核心：**改配置不改代码**。注意改 `.env` 后必须手动重启——uvicorn `--reload` 只监听 `.py` 文件，不看 `.env`。

## 六、坑位速查

| 现象 | 原因 / 解决 |
| --- | --- |
| `settings.api_key` 取不到值 | `.env` 不在仓库根目录，或键名少了 `DEEPSEEK_` 前缀 |
| `Extra inputs are not permitted` | 加 `extra="ignore"` |
| `'Settings' object has no attribute 'API_KEY'` | 属性名是字段名 `api_key`，不是环境变量名 |
| 401 `api key: ******** is invalid` | 把 `SecretStr` 本体传给了 SDK → `.get_secret_value()` |
| 改 `.env` 不生效 | 重启 uvicorn（`--reload` 不监听 `.env`） |
| `.env` 出现在 `git status` | `.gitignore` 缺行或已被 add → `git rm --cached .env` |

一句话：**`Settings` 把配置收进一个类并在 import 时 fail-fast，`SecretStr` 保证密钥只在 `get_secret_value()` 一处露明文，`BaseModel`+`Field` 用 422 和 `loc` 路径把请求挡在业务之前——配置和入参从此都有了单一事实来源。**
