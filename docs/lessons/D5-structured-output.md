# D5 · 结构化输出（JSON mode + Pydantic 校验 + 重试）

- 日期：12/16 周三
- 用时：2h
- 改动：`src/notebooks/0w-20261216/*`、`src/api/main.py`
- 前置：D4 完成（async client、`settings`、`client` 在 `src/llm.py`）

## Why（只读）

模型输出的是**自然语言**，程序要的是**确定结构**。

后面让它"决定调哪个工具、参数是什么"，或者从简历里抽姓名年限，都不能靠人读。但"让模型输出 JSON"并不可靠：它可能加解释、套 ```json 代码块、字段名写错、数字写成"三年半"。

今天搭三道防线：

| 防线 | 保证 | 不保证 |
|---|---|---|
| JSON mode | 语法上是 JSON | 字段对、值对 |
| Pydantic 校验 | 结构符合 schema | 内容真实 |
| 失败重试 | 把错误讲给模型改一次 | 无限重试（要设上限） |

**明天的 Tool Calls，本质就是"模型输出 JSON + 你解析执行"。** 今天练熟这个机制，明天只是换个 schema。

## What（只读）

1. **JSON mode**：传 `response_format={"type": "json_object"}`。**prompt 里必须出现 "json" 字样**。
2. **校验**：`json.loads(content)` → `ResumeInfo.model_validate(data)`。格式错抛 `JSONDecodeError`，结构错抛 `ValidationError`。
3. **重试**：捕获异常 → 把上次输出和错误原因作为新消息追问一次 → 最多 1 次。
4. **`temperature=0`**：抽取类任务要稳定，不要发散。

## 通勤读（不占晚上 2h）

| 时段 | 读什么 | 读到能回答 |
|---|---|---|
| 上午 | FastAPI Tutorial：Dependencies（依赖注入） | 依赖注入解决什么复用问题？和 Spring 的 `@Autowired` 比差在哪？ |
| 下午 | Hello-Agents 第 2 章 智能体发展史 | 符号主义 Agent 为什么失败？ |

## How

### S1（20 分钟）先看清"不约束"和"约束"的差别

新建 `src/notebooks/0w-20261216/structured_output.py`：

```python
from openai import OpenAI

from src.config import settings

client = OpenAI(
    api_key=settings.api_key.get_secret_value(),
    base_url=settings.base_url,
)

TEXT = "张三，5年 Python 后端经验，熟悉 FastAPI、Docker、LangChain。"
SYSTEM = (
    "提取这个人的姓名、技能列表、工作年限，只输出 JSON，"
    "字段名必须是 name（字符串）、skills（字符串数组）、years（整数）。"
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


print("=== 不开 JSON mode ===")
print(repr(call(False)))
print("=== 开 JSON mode ===")
print(repr(call(True)))
```

运行（注意 `PYTHONPATH=.`）：

```bash
cd ~/ai/agent-lab
PYTHONPATH=. uv run python src/notebooks/0w-20261216/structured_output.py
```

**预期**：

```
=== 不开 JSON mode ===
'```json\n{"name": "张三", ...}\n```'      ← 可能带代码块或解释
=== 开 JSON mode ===
'{"name": "张三", "skills": [...], "years": 5}'   ← 纯 JSON
```

**S1 判据**：两次输出**格式**不同、内容差不多。JSON mode 只改格式，不改智力。

### S2（15 分钟）用 Pydantic 接住它

在刚才文件末尾追加：

```python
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
```

**预期**：

```
解析成功: name='张三' skills=['Python', 'FastAPI', 'Docker', 'LangChain'] years=5
转 dict: {'name': '张三', 'skills': [...], 'years': 5}
```

**S2 判据**：能说清 `json.loads` 和 `model_validate` 各管什么（前者管"是不是 JSON"，后者管"字段对不对"）。

### S3（25 分钟）写成接口 `/extract`（先不加重试）

`src/api/main.py` 顶部 import 补（`HTTPException` 是第一次用到）：

```python
from fastapi import HTTPException
from pydantic import BaseModel, Field, ValidationError
```

如果还没有，确认有：

```python
from src.llm import client
```

在模型定义区加入：

```python
class ResumeInfo(BaseModel):
    name: str = Field(..., min_length=1, max_length=50)
    skills: list[str] = Field(default_factory=list)
    years: int = Field(..., ge=0, le=60)


class ExtractRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=5000)


EXTRACT_SYSTEM = (
    "你是信息抽取器。只输出一个 JSON 对象，不要解释，不要 markdown 代码块。"
    "字段：name（字符串）、skills（字符串数组）、years（整数，工作年限）。"
)


@app.post("/extract", response_model=ResumeInfo)
async def extract(req: ExtractRequest):
    resp = await client.chat.completions.create(
        model=settings.model,
        messages=[
            {"role": "system", "content": EXTRACT_SYSTEM},
            {"role": "user", "content": req.text},
        ],
        response_format={"type": "json_object"},
        temperature=0,
        extra_body={"thinking": {"type": "disabled"}},
    )
    content = resp.choices[0].message.content or ""
    try:
        return ResumeInfo.model_validate(json.loads(content))
    except (json.JSONDecodeError, ValidationError) as e:
        raise HTTPException(status_code=502, detail=f"模型输出不合法: {e}")
```

**预期**：

```bash
curl -s -X POST http://127.0.0.1:8000/extract \
  -H 'Content-Type: application/json' \
  -d '{"text":"张三，5年 Python 后端经验，熟悉 FastAPI、Docker"}'
# {"name":"张三","skills":["Python","FastAPI","Docker"],"years":5}
```

**S3 判据**：`/docs` 里有 `/extract`，响应 schema 是 `ResumeInfo`；`{"text":""}` 返回 422。

### S4（20 分钟）加重试，最多一次

在 `main.py` 顶部加：

```python
import logging

logger = logging.getLogger("agent_lab")
```

把 `extract` 路由替换成：

```python
async def extract_resume(text: str) -> ResumeInfo:
    messages = [
        {"role": "system", "content": EXTRACT_SYSTEM},
        {"role": "user", "content": text},
    ]
    for attempt in range(2):               # 0 = 首次，1 = 重试一次
        resp = await client.chat.completions.create(
            model=settings.model,
            messages=messages,
            response_format={"type": "json_object"},
            temperature=0,
            extra_body={"thinking": {"type": "disabled"}},
        )
        content = resp.choices[0].message.content or ""
        try:
            return ResumeInfo.model_validate(json.loads(content))
        except (json.JSONDecodeError, ValidationError) as e:
            logger.warning("extract 第 %d 次输出不合法: %s", attempt + 1, e)
            if attempt == 1:
                raise HTTPException(status_code=502, detail=f"模型两次输出都不合法: {e}")
            messages.append({"role": "assistant", "content": content})
            messages.append({
                "role": "user",
                "content": f"你刚才的输出不合法：{e}。请只输出符合要求的 JSON。",
            })
    raise HTTPException(status_code=500, detail="unreachable")


@app.post("/extract", response_model=ResumeInfo)
async def extract(req: ExtractRequest):
    return await extract_resume(req.text)
```

**预期**：正常样本一次过。第一次输出不合法时会看到 1 条 warning，然后第二次成功；**只出现 1 条 warning 是正常的**——说明重试救回来了。只有两次都不合法才会出现 2 条 warning 并返回 502。可以用 `src/notebooks/0w-20261216/check_retry.py` 用假 client 固定验证这两条路径。

**S4 判据**：能指着代码说清"为什么最多两次""为什么重试要带上 assistant 的原输出"（不带，模型不知道错在哪）。

### S5（10 分钟）跑 5 段脏数据

新建 `src/notebooks/0w-20261216/check_extract.py`：

```python
from fastapi.testclient import TestClient

from src.api.main import app

CASES = [
    "张三，5年 Python 后端经验，熟悉 FastAPI、Docker。",
    "李四，应届生，会 Java 和 MySQL。",
    "王五 | 8年 | Python, Go, K8s | 北京",
    "赵六，三年半前端，React/Vue，也写一点 Node。",
    "这是一段完全没有个人信息的文本，用来测试模型会不会胡编。",
]

with TestClient(app) as c:
    ok = 0
    for i, text in enumerate(CASES, 1):
        r = c.post("/extract", json={"text": text})
        print(i, r.status_code, r.json())
        ok += r.status_code == 200
    print(f"成功 {ok}/5")
```

```bash
PYTHONPATH=. uv run python src/notebooks/0w-20261216/check_extract.py
```

**预期**：至少 4/5 返回 200。**第 5 条可能也返回 200——但内容可能是编的。** 这不是 bug，是今天三道防线的边界：JSON mode 管语法、Pydantic 管结构，**没人管真假**。

### S6（10 分钟）提交

```bash
git add -A
git commit -m "D5: structured output"
```

## Verify

```bash
cd ~/ai/agent-lab

# 能导入
uv run python -c "import src.api.main; print('ok')"

# 空文本 → 422
curl -s -o /dev/null -w "%{http_code}\n" -X POST http://127.0.0.1:8000/extract \
  -H 'Content-Type: application/json' -d '{"text":""}'

# 正常抽取
curl -s -X POST http://127.0.0.1:8000/extract \
  -H 'Content-Type: application/json' \
  -d '{"text":"张三，5年 Python 后端经验，熟悉 FastAPI、Docker"}'

# 脏数据
PYTHONPATH=. uv run python src/notebooks/0w-20261216/check_extract.py
```

## Done

- [ ] `/extract` 出现在 `/docs`，响应 schema 是 `ResumeInfo`
- [ ] 正常样本返回 name / skills / years
- [ ] `{"text":""}` 返回 422
- [ ] 5 段脏数据至少 4 个 200
- [ ] 重试上限是 1 次，能指出 `attempt == 1` 那个分支
- [ ] 能脱稿说清 JSON mode 保证什么、不保证什么
- [ ] 已 commit

## 卡住时

| 报错 / 现象 | 原因 | 解法 |
|---|---|---|
| 400 / 提示 response_format 必须包含 json | prompt 里没有 "json" | 系统提示词保留 "JSON" |
| `解析失败: Field required`（如模型输出了 `years_of_experience`） | 只说了"输出 JSON"，没规定字段名；JSON mode 只管语法不管字段 | 在 prompt 里写死字段名和类型（本课 S1 的 SYSTEM 已这样写）；这也是 S4 重试存在的原因 |
| 输出带 ```json 代码块 | 没传 JSON mode 或模型不配合 | 确认传了 `response_format`；仍出现就按解析失败走重试 |
| `ValidationError: Input should be a valid integer` | 模型给了 "5年" / "三年半" | prompt 加示例；重试里附错误；别放宽成 `str` 逃避 |
| 测试里 `Event loop is closed` | `TestClient` 没当上下文管理器 | `with TestClient(app) as c:` |
| 接口还是旧行为 | uvicorn 没重启 / `.env` 改了不自动 reload | 重启服务 |
| `settings.api_key` 取不到 | 它现在是 `SecretStr` | 用 `.get_secret_value()` |
