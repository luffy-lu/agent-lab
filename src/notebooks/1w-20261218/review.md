# D7 复习：pytest 测试与 W1 周复盘

## 一、今天解决什么问题

D3-D6 每次改配置、加校验、加工具，都要手动 `curl` 一遍——不可持续。测试的作用就一句话：**以后改任何代码，3 秒钟告诉你有没有改坏**。前两天的坑（`Event loop is closed`、422 的 `loc`）今天全部变成自动化断言。

周复盘是另一半：一周学了很多，**没有回忆等于没学**——周五最后 30 分钟，把"做了什么、会讲什么、下一步是什么"写下来（`docs/周复盘.md`）。改动落在 `src/tests/*`、`pyproject.toml`、`docs/周复盘.md`。

## 二、pytest 的六条基本功

| # | 概念 | 内容 |
| --- | --- | --- |
| 1 | 自动发现 | 文件名 `test_*.py` + 函数 `test_*`，`uv run pytest` 就收集 |
| 2 | `assert` | 失败时打印断言两边的值——不用肉眼 diff |
| 3 | `TestClient` | 不起服务调接口；**必须 `with`**，保证同一个事件循环 |
| 4 | `monkeypatch` | 临时改环境变量，测完自动还原 |
| 5 | 只测不花钱的 | 校验、路由、配置、工具函数；真调模型的端到端单独标 |
| 6 | `pytest.raises` | 断言"必须抛异常" |

`pyproject.toml` 只加了三行：

```toml
[tool.pytest.ini_options]
testpaths = ["src/tests"]
```

只收集到 3 个测试时，按"testpaths → 文件名 → 函数名"三处排查。

## 三、两个测试文件（D7 的 9 个测试）

**`test_config.py`（3 个）——测 D3 的 `Settings`：**

```python
def test_env_override(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_MODEL", "test-model")
    s = Settings(api_key="test-key")
    assert s.model == "test-model"          # 环境变量 > 字段默认值


def test_missing_key(monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)            # 关掉 .env，否则真 Key 会救场
```

**`test_api.py`（6 个）——测接口校验，一个都不调模型：**

| 测试 | 打什么 | 断言 |
| --- | --- | --- |
| `test_health` | `GET /health` | 200 + `{"status":"ok"}` |
| `test_echo_validation` | `POST /echo {"text":""}` | 422，`loc==["body","text"]` |
| `test_echo_nested_validation` | `meta.tags` 给字符串 | 422，`loc==["body","meta","tags"]` |
| `test_chat_missing_message` | `POST /chat {}` | 422 |
| `test_extract_missing_text` | `POST /extract {}` | 422 |
| `test_tools_requires_message` | `POST /chat/tools {}` | 422 |

两个必须记住的写法：

```python
with TestClient(app) as c:        # 不写 with → Event loop is closed（D4 预告的坑）
    r = c.post("/echo", json={"text": ""})
assert r.json()["detail"][0]["loc"] == ["body", "text"]   # D3 的 loc 路径
```

预期：`uv run pytest -v` → **9 passed**，且全程不访问网络。如今 `src/tests/` 里还有 `test_rag_metrics.py`（RAG 切块/命中率指标，同样不碰模型），是后来补的——D7 的主体仍是 config 3 + api 6。

## 四、测试分层：什么进默认集，什么不进

```text
进默认集（免费、稳定）：  配置默认值/覆盖/缺错、路由 404/422、字段校验、纯函数
不进默认集（花钱、不稳）：真调模型的 /chat、/extract 端到端
                          → 以后用 pytest -m integration 单独管
```

一条自检：**"如果代码坏了，哪个测试会红"**——把 `Field(min_length=1)` 改成 `0`，`test_echo_validation` 立刻红；改错 `env_prefix`，`test_env_override` 红。说不出这个对应关系，说明测试只是摆设。

本课**没有 conftest.py**，用的全是 pytest 内置 fixture（`monkeypatch`）；测试再多时再抽公共 fixture。

## 五、W1 周复盘（同一天的另一半交付）

`docs/周复盘.md` 三段结构：

| 段 | 写什么 |
| --- | --- |
| 1. 交付物 | D1 环境+语法 → D2 FastAPI+SSE → D3 Pydantic 配置 → D4 async → D5 结构化输出 → D6 Tool Calls → D7 测试+复盘；外加没完成/挪走的 |
| 2. 能脱稿讲清的 | 打勾：ReAct 循环、Function Calling 原理、为什么必须有 max_steps、为什么重试要带 assistant 原输出；写下讲不清的 |
| 3. 下一步 | 简历上这周能多写的一行；下周（RAG）第一件事 |

复盘的价值在**输出倒逼输入**：第 2 段四个题目恰好是 W1 的四个核心机制（D6 的 ReAct/FC、D6 的 max_steps、D5 的重试），能脱稿讲清才算学会。

## 六、坑位速查

| 现象 | 原因 / 解决 |
| --- | --- |
| `Event loop is closed` | `with TestClient(app) as c:` 必须写 |
| `ModuleNotFoundError: src` | 在仓库根目录跑；或 `PYTHONPATH=. uv run pytest` |
| 测试访问了真实模型 | 有测试在 `POST /chat`、`/extract` —— 移出默认集 |
| `test_missing_key` 没抛异常 | `_env_file=None` 没生效，或 `.env` 还有 key |
| 只收集到 3 个测试 | `testpaths` / 文件名 / 函数名三处查 |
| 断言 `loc` 不一致 | 先打印 `r.json()` 看真实结构，再改断言 |

一句话：**pytest 把前四天的手动 curl 变成 3 秒钟的 9 个绿点——只测不花钱的层、`with TestClient` 和 `monkeypatch` 是两个保命写法；周复盘再把"学过"逼成"能脱稿讲"，一周才算闭环。**
