# D5 检测题（结构化输出）

建议先合上笔记作答，再对照答案。

## 1. 三道防线各保证什么、不保证什么？JSON mode 的使用前提是什么？

| 防线 | 保证 | 不保证 |
|---|---|---|
| JSON mode | 输出**语法上**是 JSON | 字段对、值对 |
| Pydantic 校验 | 结构符合 schema（字段名/类型/范围） | 内容真实 |
| 失败重试 | 把上次错误讲给模型改一次 | 无限重试——必须设上限 |

JSON mode 的前提：**prompt 里必须出现 "json" 字样**，否则 API 返回 400（`response_format` 要求请求文本含 json）。另外注意它只改格式不改智力——开关两次，内容差不多，格式不同。

一句话：**JSON mode 管"是不是 JSON"，Pydantic 管"字段对不对"，重试管"错了给一次改的机会"——没有一层管内容真假。**

## 2. `json.loads` 和 `ResumeInfo.model_validate` 各管什么？失败分别抛什么？

```text
json.loads(content)                 → 管"是不是合法 JSON"    失败抛 JSONDecodeError
ResumeInfo.model_validate(data)     → 管"字段名/类型/范围"    失败抛 ValidationError
```

两者串起来：`ResumeInfo.model_validate(json.loads(content))`。在 `extract_resume` 里它们被同一个 `except (json.JSONDecodeError, ValidationError)` 捕获——因为对重试逻辑来说是同一件事：**这次输出不可用**。

`ResumeInfo` 的具体约束：`name` 1..50 字符、`skills` 默认空字符串数组、`years` 整数且 0..60。所以模型把 `years` 写成 `years_of_experience` 会报 `Field required`，写成 `"三年半"` 会报 `Input should be a valid integer`——JSON 合法但 Pydantic 拒收。

一句话：**`loads` 验语法、`model_validate` 验 schema，两个异常殊途同归到"重试或 502"。**

## 3. 重试循环为什么是 `range(2)`？重试时 messages 里多了哪两条消息？

`for attempt in range(2)`：0 = 首次，1 = 重试——**最多问 1 次**。`attempt == 1` 再失败就 `raise HTTPException(502, "模型两次输出都不合法")`，不会无限打模型。

重试时追加两条：

```python
messages.append({"role": "assistant", "content": content})   # ① 上次的原输出
messages.append({"role": "user",
                 "content": f"你刚才的输出不合法：{e}。请只输出符合要求的 JSON。"})  # ② 错误原因
```

① 必须带——**不带原输出，模型不知道自己错在哪**；② 带真实的异常文本（如 `Field required`），比空喊"重新输出"有效。

验证口径（`check_retry.py`，假 client 不打真模型）：

```text
首败再成功 → calls=2, warnings=1     两次都失败 → calls=2, warnings=2, 502     一次成功 → calls=1, warnings=0
```

一句话：**`range(2)` 是上限，原输出 + 错误原因是重试的弹药——"只出现 1 条 warning"恰好说明重试救回来了。**

## 4. `check_retry.py` 为什么用假 client？它怎么伪造和截获？

**目的**：把"重试逻辑对不对"和"模型会不会答对"拆开——真模型输出不确定，断言写不了；假 client 让三条路径每次都稳定复现。

```python
class FakeCompletions:
    async def create(self, **kwargs):
        self.calls += 1
        content = self._contents.pop(0)          # 按预置序列吐内容
        return SimpleNamespace(choices=[SimpleNamespace(
            message=SimpleNamespace(content=content))])
```

- **伪造**：`SimpleNamespace` 拼出 `resp.choices[0].message.content` 的最小结构，不依赖 SDK 内部类；
- **注入**：`main.client = fake`，跑完 `finally` 里换回 `original_client`，不污染后续测试；
- **截获**：自定义 `logging.Handler`（`Capture.emit`）把 `logger.warning` 收进列表，用 `len(capture.messages)` 断言 warning 条数，而不是肉眼看终端。

`INVALID` 用的花样：字段名写成 `years_of_experience`——JSON 合法、Pydantic 报 `Field required`，正好证明 JSON mode 管不了字段名。

一句话：**假响应管输入、Capture 管输出、finally 管现场——三件事齐了，重试逻辑才能离线断言。**

## 5. `check_extract.py` 跑 5 段脏数据，"至少 4/5 返回 200"够了吗？第 5 条说明什么？

不够，但这是**有意的判据**。5 段覆盖：规整文本、"应届生"（无年限）、竖线格式、"三年半"（非整数）、**完全没有个人信息**。预期至少 4 个 200。

关键在第 5 条：**它可能也返回 200——但内容可能是编的**。这不是 bug，是三道防线共同的边界：

- JSON mode 保证输出是合法 JSON；
- Pydantic 保证字段结构合法；
- **没有任何一层检查信息是否来自原文**——模型对无信息文本照样能编出结构完美的 `{name, skills, years}`。

要防编造，需要 grounding/引用（后面 RAG 的事）。另外测试细节：`with TestClient(app) as c:` 必须包住，否则报 `Event loop is closed`；空文本 `{"text":""}` 应返回 422（`ExtractRequest` 的 `min_length=1` 挡住）。

一句话：**200 只证明"格式过关"，不证明"抽得对"——第 5 段脏数据就是用来暴露"没人管真假"这条边界的。**
