# D3 检测题（Pydantic Settings 配置）

建议先合上笔记作答，再对照答案。

## 1. 环境变量的读取优先级是什么？`env_prefix` 起什么作用？

优先级（从高到低）：

```text
init kwargs（Settings(api_key="x")） > 环境变量 > .env 文件 > 字段默认值
```

`env_prefix="DEEPSEEK_"` 让字段和环境变量解耦：字段 `api_key` 对应读 `DEEPSEEK_API_KEY`，字段 `model` 对应 `DEEPSEEK_MODEL`——`.env` 里所有键统一带前缀，避免和系统环境变量撞名。注意两条大小写规则：**环境变量匹配不区分大小写**（`case_sensitive=False`），但**属性访问区分大小写**，只能写 `settings.api_key`，写 `settings.API_KEY` 会 `AttributeError`。

```python
model_config = SettingsConfigDict(
    env_file=".env", env_file_encoding="utf-8",
    case_sensitive=False, env_prefix="DEEPSEEK_", extra="ignore",
)
```

一句话：**前缀隔离命名空间、优先级决定"谁覆盖谁"——测试里用 init kwargs 覆盖一切，生产里用环境变量覆盖 `.env`。**

## 2. `settings.api_key` 打印出来是什么？直接传给 OpenAI SDK 会怎样？

类型是 `SecretStr`，`print(settings.api_key)` 得到 `**********`——日志和报错天然不泄密。要明文必须显式解包：

```python
client = AsyncOpenAI(
    api_key=settings.api_key.get_secret_value(),   # 唯一正确取法
    base_url=settings.base_url,
    timeout=settings.timeout,
)
```

如果把 `settings.api_key` **对象本身**传给 SDK，客户端拿到的字面量就是 `**********`，请求会 401，报 `Your api key: ******** is invalid`。对照：

| 写法 | 得到 | 结果 |
|---|---|---|
| `str(settings.api_key)` | `**********` | 适合打印 |
| `settings.api_key.get_secret_value()` | `sk-...` 明文 | 适合发请求 |
| 直接传对象 | `**********` 被当 key | 401 |

一句话：**`SecretStr` 的设计就是"明文只在 `get_secret_value()` 一处出现"——忘了解包，密钥安全了、服务也挂了。**

## 3. 为什么 `Settings()` 放在模块顶层？配置错了会在什么时候暴露？

`settings = Settings()` 写在 `src/config.py` 顶层，意味着 **import 时就执行一次**：缺 `DEEPSEEK_API_KEY` 会立刻抛 `ValidationError`，进程起不来——这叫 fail-fast。对比"用到时才读"的方案：

| | fail-fast（本课） | 惰性读取 |
|---|---|---|
| 配置错误暴露时机 | 服务启动 / import 时 | 第一个请求失败时 |
| 后果 | 起不来，立刻改配置 | 线上跑了半天才发现 |
| 代价 | 测试要给足参数（`Settings(api_key="test-key")`） | 测试"碰巧"能过 |

所以 D7 的 `test_missing_key` 要用 `Settings(_env_file=None)` **显式关掉 `.env`**，否则真文件里的 Key 会让"缺 Key 应报错"的断言失效。

一句话：**把校验放在 import 时，配置错误就从线上事故变成启动报错——这就是 fail-fast。**

## 4. `POST /chat {}` 和 `POST /chat {"message":""}` 分别返回什么？`loc` 怎么读？

两者都返回 422（不进业务逻辑），差异在 `detail[0]`：

| 请求 | `type` | `loc` |
|---|---|---|
| `{}`（缺字段） | `missing` | `["body", "message"]` |
| `{"message":""}`（空串） | `string_too_short` | `["body", "message"]` |
| `/echo` 且 `meta.tags` 是字符串 | 类型错 | `["body", "meta", "tags"]` |

`loc` 是**一路到字段的路径**：`body` → 嵌套模型 `meta` → 字段 `tags`。嵌套越深越能体现价值——前端拿到路径就能直接标红到具体输入框。这对应 `Field(..., min_length=1, max_length=2000)` 的约束：`...` 表示必填，`min_length=1` 挡住空串。

一句话：**422 的 `loc` 是字段级导航、`type` 是错误原因——两者都由 `Field` 约束在进接口前触发。**

## 5. 换模型为什么要改 `.env` 而不是改代码？改完 `.env` 要做什么？

代码里模型名只有一处来源：`model=settings.model`（`src/config.py` 默认 `deepseek-flash`）。改 `.env` 的 `DEEPSEEK_MODEL=deepseek-v4-pro` 后重启，`/chat` 就换模型——**不改一行代码**。这正是 D3 的验收项：配置与代码解耦。

两个必须记住的操作细节：

```text
1. 改 .env 后手动重启 uvicorn —— --reload 只监听 .py，不看 .env
2. .env 不能进 git：git check-ignore -v .env 核对；
   .env.example 只放占位值（DEEPSEEK_TEMPERATURE=0.1、DEEPSEEK_TIMEOUT=30）
```

一句话：**配置的单一事实来源在 `.env`，代码只读 `settings`——换模型、调温度、改超时都走配置，改完记得重启。**
