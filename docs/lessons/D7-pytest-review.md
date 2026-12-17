# D7 · pytest 与周复盘（W1 周五，2h）

- 日期：12/18 周五
- 用时：2h
- 改动：`src/tests/*`、`pyproject.toml`、`docs/周复盘.md`
- 前置：D6 完成

## Why（只读）

前两天改配置、加校验、加工具，每次都要手动 `curl` 一遍——这不可持续。测试的作用就一句话：**以后改任何代码，3 秒钟告诉你有没有改坏**。

周复盘则是另一件被忽略的事：一周学了很多，但没有回忆，等于没学。周五最后 30 分钟，把"做了什么、会讲什么、下一步是什么"写下来。

## What（只读）

1. **pytest 自动发现**：文件名 `test_*.py`、函数 `test_*`，跑 `uv run pytest` 就会收集。
2. **`assert`**：pytest 失败时会打印断言两边的值。
3. **`TestClient`**：不用起服务就能调接口；必须用 `with`，保证同一个事件循环。
4. **`monkeypatch`**：临时改环境变量，测配置覆盖。
5. **测试只测不花钱的部分**：校验、路由、配置、工具函数；调模型的"端到端测试"单独标出来，不要每次 CI 都跑（费钱又不稳定）。
6. **`pytest.raises`**：断言必须抛异常。

## 通勤读（不占晚上 2h）

| 时段 | 读什么 | 读到能回答 |
|---|---|---|
| 上午 | [DeepSeek Tool Calls 指南](https://api-docs.deepseek.com/zh-cn/guides/tool_calls/) | `tools` schema 里哪个字段决定"什么时候调"？（description，不是 name） |
| 下午 | Hello-Agents 第 3 章上半（Transformer 部分可快读） | 上下文窗口、token、temperature 三个词一句话解释 |

## How

### S1（20 分钟）测试配置

新建 `src/tests/test_config.py`：

```python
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
```

**预期**：`uv run pytest src/tests/test_config.py -v` 3 passed。

### S2（25 分钟）测试接口

新建 `src/tests/test_api.py`：

```python
from fastapi.testclient import TestClient

from src.api.main import app


def test_health():
    with TestClient(app) as c:
        r = c.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_echo_validation():
    with TestClient(app) as c:
        r = c.post("/echo", json={"text": ""})
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["body", "text"]


def test_echo_nested_validation():
    with TestClient(app) as c:
        r = c.post("/echo", json={"text": "hi", "meta": {"tags": "not-a-list"}})
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["body", "meta", "tags"]


def test_chat_missing_message():
    with TestClient(app) as c:
        assert c.post("/chat", json={}).status_code == 422


def test_extract_missing_text():
    with TestClient(app) as c:
        assert c.post("/extract", json={}).status_code == 422


def test_tools_requires_message():
    with TestClient(app) as c:
        assert c.post("/chat/tools", json={}).status_code == 422
```

**预期**：6 passed（连同配置 3 个，共 9 个）。

> 注意这些测试**不调用模型**。真正花钱的 `/chat` 端到端不要放进默认测试集；以后用 `pytest -m integration` 单独管。

### S3（15 分钟）加 pytest 配置并跑全套

在 `pyproject.toml` 末尾追加：

```toml
[tool.pytest.ini_options]
testpaths = ["src/tests"]
```

```bash
uv run pytest -v
```

**预期**：9 passed。如果只有配置测试被收集，检查 `testpaths` 和文件名。

### S4（15 分钟）写周复盘

填 `docs/周复盘.md`（没有就新建）：

```markdown
# W1 周复盘（12/12–12/20）

## 1. 交付物
- [x] D1 环境 + 15 个语法练习
- [x] D2 FastAPI + SSE
- [x] D3 Pydantic + 配置
- [x] D4 async + gather
- [x] D5 结构化输出
- [x] D6 手写 Tool Calls
- [x] D7 测试 + 复盘
没完成/挪走的：

## 2. 能脱稿讲清的（打勾）
- [ ] ReAct 循环
- [ ] Function Calling 原理
- [ ] 为什么必须有 max_steps
- [ ] 为什么重试要带 assistant 原输出
讲不清的是：

## 3. 下一步
- 简历上这周能多写的一行：
- 下周（RAG）第一件事：
```

### S5（10 分钟）提交

```bash
git add -A
git commit -m "D7: pytest + weekly review"
```

## Verify

```bash
cd ~/ai/agent-lab
uv run pytest -v
```

期望：9 passed。

## Done

- [ ] `test_config.py` 3 个测试通过（含缺失 Key 报错）
- [ ] `test_api.py` 6 个测试通过（含嵌套字段 loc 断言）
- [ ] `uv run pytest -v` 全是绿，且没访问网络
- [ ] `docs/周复盘.md` 填完了三个部分
- [ ] 能指出一个"如果代码坏了，哪个测试会红"
- [ ] 已 commit

## 卡住时

| 现象 | 解决 |
|---|---|
| `Event loop is closed` | `TestClient(app)` 必须写成 `with TestClient(app) as c:` |
| `ModuleNotFoundError: src` | 在仓库根目录跑；或 `PYTHONPATH=. uv run pytest` |
| 测试里访问了真实模型 | 检查有没有不小心在测试里 `POST /chat`、`/extract`；把它们从默认测试集拿掉 |
| `test_missing_key` 没抛异常 | `_env_file=None` 是否生效；`.env` 里是否还有 key；或用 `monkeypatch.delenv` |
| 只收集到 3 个测试 | `testpaths` 配错；文件名不是 `test_*.py`；函数名不是 `test_*` |
| 断言 `loc` 不一致 | 先打印 `r.json()` 看真实结构，再改断言（不要反过来） |
