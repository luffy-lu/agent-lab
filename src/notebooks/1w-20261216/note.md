# 结构化输出：JSON mode + Pydantic 校验 + 失败重试

## 一句话

模型输出的是自然语言，程序要的是确定结构——D5 用三道防线把它接住：JSON mode 管语法、Pydantic 管字段、失败重试把错误讲给模型改一次（最多 1 次），最终以 `/extract` 接口 + 两个校验脚本落地。

## 为什么需要三道防线

| 防线 | 保证 | 不保证 |
|---|---|---|
| JSON mode（`response_format={"type":"json_object"}`） | 输出**语法上**是 JSON | 字段对、值对 |
| Pydantic 校验（`ResumeInfo.model_validate`） | 结构符合 schema | 内容真实 |
| 失败重试（最多 1 次） | 把上次错误讲给模型再改一次 | 无限重试（必须设上限） |

**明天的 Tool Calls 本质就是"模型输出 JSON + 你解析执行"**——D5 练熟这个机制，D6 只是换个 schema。

## 流程图（Mermaid）

```mermaid
flowchart TD
    subgraph req[入口]
        A["POST /extract {text}<br/>ExtractRequest 校验 1..5000 字符"]
    end

    subgraph loop[extract_resume：最多 2 次]
        B["messages = [system, user]<br/>system 写死字段 name/skills/years"]
        C["for attempt in 0..1<br/>create(response_format=json_object,<br/>temperature=0, thinking=disabled)"]
        D["content = resp.choices[0].message.content"]
        E{"json.loads(content)<br/>→ ResumeInfo.model_validate"}
        F["返回 ResumeInfo<br/>response_model 即契约"]
        G["logger.warning 第 attempt+1 次不合法"]
        H{"attempt == 1?"}
        I["append assistant 原输出<br/>append user：你刚才的输出不合法：{e}<br/>请只输出符合要求的 JSON"]
        J["HTTPException 502<br/>模型两次输出都不合法"]
    end

    A --> B --> C --> D --> E
    E -- 成功 --> F
    E -- JSONDecodeError / ValidationError --> G --> H
    H -- 否（还有 1 次机会）--> I --> C
    H -- 是 --> J
```

## 流程图（纯文本）

```
POST /extract {text}
    → ExtractRequest 校验（1..5000 字符，空文本 422）
    → extract_resume(text)：
         messages = [system, user]
         for attempt in 0,1:                     ← 首次 + 重试一次
             create(response_format=json_object, temperature=0)
             content = message.content
             try:
                 json.loads(content)             ← 管"是不是 JSON"
                 ResumeInfo.model_validate(...)  ← 管"字段对不对"
                 → 返回 ResumeInfo
             except (JSONDecodeError, ValidationError) as e:
                 logger.warning(...)
                 attempt == 1 → 502（两次都不合法）
                 否则 messages += assistant 原输出
                          + user「你刚才的输出不合法：{e}，请只输出 JSON」
                 → 回到循环顶再问一次
```

## 节点功能表

| 文件 / 节点 | 作用 | 输入 → 输出 |
|---|---|---|
| `structured_output.py` | 对照实验：同一段话开/关 JSON mode 各调一次 | TEXT → 开关两种格式的字符串 |
| `call(json_mode)` | 用 `**kwargs` 开关 `response_format` | bool → `content` 文本 |
| `ResumeInfo` | 抽取契约：name 1..50 字符、skills 字符串数组、years 0..60 | dict → 校验后的模型 |
| `/extract` 路由 | `response_model=ResumeInfo`，Pydantic 入参出参挡两端 | `{text}` → `{name, skills, years}` |
| `extract_resume()` | 带重试的抽取核心：`for attempt in range(2)` | text → `ResumeInfo` / 502 |
| `check_retry.py` | 假 client 固定返回，验证重试三条路径（不打真模型） | 预置 content 序列 → 断言 calls/warnings/status |
| `check_extract.py` | 5 段脏数据打真接口 | list[str] → `成功 n/5` |

## 关键代码：重试循环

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
```

要点：

- **重试要带上 assistant 的原输出**——不带，模型不知道自己错在哪；
- **`attempt == 1` 分支就是"最多重试 1 次"的上限**，超过即 502，不会无限打模型；
- `raise HTTPException` 从 `except` 内抛出，不会被同一个 `except` 二次捕获（Python 3 会异常链，但不进重试逻辑）。

## 关键代码：不约束 vs 约束（`structured_output.py`）

```python
def call(json_mode: bool) -> str:
    kwargs = {"response_format": {"type": "json_object"}} if json_mode else {}
    resp = client.chat.completions.create(..., temperature=0, **kwargs)
    return resp.choices[0].message.content or ""
```

| | 不开 JSON mode | 开 JSON mode |
|---|---|---|
| 输出 | 可能带 `` ```json `` 代码块或解释 | 纯 JSON 字符串 |
| 改变的是 | — | **只改格式，不改智力**（两次内容差不多） |
| 字段名 | 靠 prompt 约束 | 仍靠 prompt 约束（mode 只管语法） |

后续接住它：`ResumeInfo.model_validate(json.loads(content))`——`json.loads` 管"是不是 JSON"，`model_validate` 管"字段对不对"，各管一层。

## 关键代码：假 client 测重试（`check_retry.py`）

不打真模型，用 `SimpleNamespace` 伪造响应，把 `main.client` 换成假的、跑完再换回：

| 场景 | 预置返回 | 断言 |
|---|---|---|
| 首败再成功 | `[INVALID, VALID]` | `calls=2`、`warnings=1`、`years=5` |
| 两次都失败 | `[INVALID, INVALID]` | `calls=2`、`warnings=2`、`HTTPException 502` |
| 一次成功 | `[VALID]` | `calls=1`、`warnings=0` |

`INVALID` 的花样是把 `years` 写成 `years_of_experience`——JSON 合法、Pydantic 报 `Field required`，正好证明 JSON mode 管不了字段名。日志用自定义 `logging.Handler`（`Capture`）截获，而不是肉眼看终端。

## 5 段脏数据（`check_extract.py`）

规整文本、"应届生"（无年限）、竖线格式、"三年半"（非整数）、**完全没有个人信息**——判据：至少 4/5 返回 200。**第 5 条可能也 200——但内容可能是编的**。这不是 bug，是三道防线的边界：JSON mode 管语法、Pydantic 管结构，**没人管真假**。

## 局限 / 坑

1. **内容真假无人管**：结构合法 ≠ 信息真实；无信息文本照样能抽出"合法 JSON"，需要 grounding/引用才能防；
2. **JSON mode 的前提**：prompt 里必须出现 "json" 字样，否则 API 直接 400；
3. **`temperature=0` 是纪律**：抽取类任务要稳定不要发散，`thinking: disabled` 同理（D4 起统一传）；
4. **别把类型放宽逃避校验**：模型给 `"三年半"` 时报 `ValidationError: Input should be a valid integer`——正解是 prompt 加示例 + 重试里附错误，不是把 `years` 改成 `str`；
5. **`settings.api_key` 是 `SecretStr`**（D3）：取值必须 `.get_secret_value()`；本目录的 `structured_output.py` 直接建同步 `OpenAI` client，`/extract` 走的则是 `src/llm.py` 的 `AsyncOpenAI`（D4）；
6. **测试要 `with TestClient(app) as c:`**：否则报 `Event loop is closed`。

## 位置与接口

```text
D3 settings（SecretStr）+ D4 AsyncOpenAI client（src/llm.py）
        ↓
D5 结构化输出（今天）：JSON mode → Pydantic → 重试 ≤1 次
        · 对照实验  structured_output.py
        · 假 client   check_retry.py（3 条路径）
        · 脏数据     check_extract.py（5 段）
        ↓ 机制同构
D6 Tool Calls：还是"模型输出 JSON + 你解析执行"，只是 schema 换成 tools
```

一句话：**JSON mode 保证"是 JSON"、Pydantic 保证"字段对"、重试保证"错了给一次改的机会"——三层各管一段，没有一层管内容真假；重试必须带原输出、必须设上限，这就是 `/extract` 里 `range(2)` 的全部含义。**
