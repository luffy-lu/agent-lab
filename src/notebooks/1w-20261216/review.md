# D5 复习：结构化输出（JSON mode + Pydantic 校验 + 重试）

## 一、今天解决什么问题

模型输出的是**自然语言**，程序要的是**确定结构**。"让模型输出 JSON"并不可靠：它可能加解释、套代码块、字段名写错、数字写成"三年半"。D5 搭三道防线：

| 防线 | 保证 | 不保证 |
|---|---|---|
| JSON mode | 语法上是 JSON | 字段对、值对 |
| Pydantic 校验 | 结构符合 schema | 内容真实 |
| 失败重试 | 把错误讲给模型改一次 | 无限重试（必须设上限） |

一句话记住定位：**明天的 Tool Calls 本质就是"模型输出 JSON + 你解析执行"**——今天练熟，D6 只是换个 schema。

## 二、对照实验：开关 JSON mode 的差别

`structured_output.py` 里 `call(json_mode)` 用一个 `**kwargs` 决定传不传 `response_format={"type": "json_object"}`：

- **不开**：输出可能带 `` ```json `` 代码块或一段解释——`repr()` 一眼看出来；
- **开了**：纯 JSON 字符串；
- 两次的**内容**差不多——JSON mode 只改格式，不改智力。

字段名靠谁？靠 prompt：SYSTEM 里写死"字段名必须是 name（字符串）、skills（字符串数组）、years（整数）"。**JSON mode 只管语法，字段对不对它不管**——这就是后面 Pydantic 层存在的理由。

## 三、两层解析：`json.loads` 与 `model_validate`

```python
info = ResumeInfo.model_validate(json.loads(content))
```

| 层 | 管什么 | 失败时抛 |
|---|---|---|
| `json.loads` | 是不是合法 JSON | `json.JSONDecodeError` |
| `ResumeInfo.model_validate` | 字段名、类型、范围对不对 | `pydantic.ValidationError` |

`ResumeInfo` 的约束：`name` 1..50 字符、`skills` 默认空字符串数组、`years` 整数且 0..60。两个异常一起 `except`，因为对重试逻辑来说它们是同一件事：**这次输出不可用**。

## 四、重试循环的三条纪律

`main.py` 的 `extract_resume(text)`：

1. **`for attempt in range(2)`**：0 = 首次，1 = 重试——**最多问 1 次**；`attempt == 1` 再失败就 `HTTPException 502`，绝不无限打模型；
2. **重试带上 assistant 的原输出**：`messages.append({"role": "assistant", "content": content})`——不带，模型不知道自己错在哪；
3. **错误原因作为新 user 消息**：`f"你刚才的输出不合法：{e}。请只输出符合要求的 JSON。"`——`e` 是真实的 `ValidationError` 文本（比如 `Field required`），比空喊"重来"有效。

配套参数：`response_format=json_object`（语法底线）、`temperature=0`（抽取要稳定）、`extra_body={"thinking": {"type": "disabled"}}`（D4 起统一）。

## 五、两个验证脚本（分层、可复现）

| 脚本 | 打真模型？ | 验证什么 | 关键断言 |
|---|---|---|---|
| `check_retry.py` | **不打**——假 client 固定返回 | 重试三条路径 | 见下表 |
| `check_extract.py` | 打——TestClient 打真 `/extract` | 5 段脏数据 | 至少 4/5 返回 200 |

`check_retry.py` 三条路径（`INVALID` = 字段名写成 `years_of_experience`，JSON 合法但 Pydantic 报错）：

```text
首败再成功 [INVALID, VALID] → calls=2, warnings=1, years=5
两次都失败 [INVALID, INVALID] → calls=2, warnings=2, HTTPException 502
一次成功   [VALID]           → calls=1, warnings=0
```

实现手法值得复用：`SimpleNamespace` 伪造 `resp.choices[0].message.content`、`main.client` 换掉再在 `finally` 换回、自定义 `logging.Handler`（`Capture`）截获 warning 计数——**把"重试逻辑"和"模型会不会答对"拆开测**。

`check_extract.py` 的 5 段脏数据里，第 5 条（完全没有个人信息）**可能也返回 200，但内容可能是编的**——这不是 bug，是三道防线共同的边界：没人管真假。

## 六、边界与纪律

- **真假无防线**：结构合法 ≠ 信息真实，要防编造得靠 grounding/引用（那是后面 RAG 的事）；
- **prompt 必须含 "json" 字样**：否则 JSON mode 直接 400；
- **别放宽类型逃避校验**：`"三年半"` 让 `years: int` 报错是**功能**，改成 `str` 是把防线拆了；
- **`settings.api_key` 是 `SecretStr`**（D3）：取值 `.get_secret_value()`；`/extract` 走 `src/llm.py` 的 `AsyncOpenAI`（D4），notebook 里是同步 `OpenAI`，两条路都见过才不混；
- **`with TestClient(app) as c:`**：不包会报 `Event loop is closed`；
- **`/extract` 出现在 `/docs`、`{"text":""}` 返回 422**——入参出参都是 Pydantic，契约两端封死。

一句话：**JSON mode 管语法、Pydantic 管字段、重试带原输出且只给一次机会——三层各守一段，`range(2)` 和 `attempt == 1` 就是这套防线的全部开关，而"内容真假"是它们共同不设防的边界。**
