# D7 笔记：pytest 断言与测试分层 + W1 周复盘

## 一句话

手动 `curl` 验证不可持续——pytest 用"文件名 `test_*.py` + 函数 `test_*`"自动发现、`assert` 失败时打印两边的值、`TestClient` 不起服务就能调接口、`monkeypatch` 临时改环境变量，默认测试集**只测不花钱的部分**（9 个测试全绿且不碰网络）；周五最后 30 分钟写 W1 周复盘：做了什么、能讲什么、下一步是什么。

## 测试全景（D7 交付的 9 个测试）

```text
uv run pytest -v   → 9 passed（testpaths = ["src/tests"]）
├─ src/tests/test_config.py（3 个，测 D3 的 Settings）
│   ├─ test_defaults          默认 model/base_url
│   ├─ test_env_override      monkeypatch 改 DEEPSEEK_MODEL → 覆盖生效
│   └─ test_missing_key       删 Key + _env_file=None → pytest.raises(ValidationError)
└─ src/tests/test_api.py（6 个，测接口校验，不调模型）
    ├─ test_health                 GET /health → 200 + {"status":"ok"}
    ├─ test_echo_validation        空 text → 422，loc=["body","text"]
    ├─ test_echo_nested_validation meta.tags 类型错 → 422，loc=["body","meta","tags"]
    ├─ test_chat_missing_message   POST /chat {} → 422
    ├─ test_extract_missing_text   POST /extract {} → 422
    └─ test_tools_requires_message POST /chat/tools {} → 422
```

## 流程图（Mermaid）

```mermaid
flowchart TD
    A["uv run pytest -v"] --> B["自动发现<br/>testpaths=src/tests<br/>文件 test_*.py + 函数 test_*"]
    B --> C{测试类型}
    C --> D["test_config.py<br/>直接实例化 Settings<br/>monkeypatch 改/删环境变量"]
    C --> E["test_api.py<br/>with TestClient(app) as c<br/>POST/GET 打本地接口"]
    D --> F{"断言 assert / pytest.raises"}
    E --> F
    F -- 通过 --> G["✅ 9 passed<br/>不访问网络、不花钱"]
    F -- 失败 --> H["打印断言两边的值<br/>定位到具体测试函数"]

    subgraph w1[W1 周复盘（同一天最后 30 分钟）]
        R1["1. 交付物<br/>D1-D7 打勾 + 没完成的"]
        R2["2. 能脱稿讲清的<br/>ReAct / Function Calling / max_steps / 重试带原输出"]
        R3["3. 下一步<br/>简历一行 + 下周 RAG 第一件事"]
    end
```

## 流程图（纯文本）

```
写测试：src/tests/test_*.py，函数名 test_*，pytest 自动收集
跑测试：uv run pytest -v（pyproject.toml 里 testpaths=["src/tests"]）
分层：
    配置层  直接 Settings(api_key="test-key")，monkeypatch 控制环境变量
    接口层  with TestClient(app) as c: 打 /health /echo /chat...，只看状态码和 loc
    禁区    真调模型的 /chat 端到端 → 不进默认集（费钱又不稳定），以后 -m integration
断言：
    assert r.status_code == 422              ← 失败时打印两边的值
    assert r.json()["detail"][0]["loc"] == ["body","meta","tags"]
    with pytest.raises(ValidationError): Settings(_env_file=None)
收尾：填 docs/周复盘.md 三段 → git commit "D7: pytest + weekly review"
```

## 测试文件与手法表

| 手法 | 用在哪 | 作用 |
|---|---|---|
| 自动发现 | `test_*.py` + `test_*` + `testpaths` | `uv run pytest` 直接跑全套；只收集到 3 个 → 查这三处 |
| `assert` | 全部测试 | 失败时打印断言两边的值，不用肉眼 diff |
| `with TestClient(app) as c:` | `test_api.py` 6 个 | 不起服务调接口；**必须 with**，否则 `Event loop is closed` |
| `monkeypatch.setenv/delenv` | `test_env_override` / `test_missing_key` | 临时改环境变量，测完自动还原 |
| `pytest.raises(ValidationError)` | `test_missing_key` | 断言"必须抛异常" |
| `_env_file=None` | `test_missing_key` | 实例化时无视真 `.env`，隔离测试环境 |
| `monkeypatch`（内置 fixture） | 配置测试 | 本课**没有 conftest.py**，用的都是 pytest 内置 fixture |

## 关键代码：三个配置测试

```python
def test_defaults():
    s = Settings(api_key="test-key")
    assert s.model == "deepseek-flash"              # 字段默认值
    assert s.base_url == "https://api.deepseek.com"


def test_env_override(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_MODEL", "test-model")
    s = Settings(api_key="test-key")
    assert s.model == "test-model"                  # 环境变量 > 默认值（D3 优先级）


def test_missing_key(monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    with pytest.raises(ValidationError):            # 必须报错
        Settings(_env_file=None)                    # 关掉 .env，否则真 Key 会救场
```

## 关键代码：接口测试的 `loc` 断言

```python
def test_echo_nested_validation():
    with TestClient(app) as c:                      # 必须 with
        r = c.post("/echo", json={"text": "hi", "meta": {"tags": "not-a-list"}})
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["body", "meta", "tags"]   # D3 的 loc 路径
```

| 层 | 断言什么 | 不断言什么 |
|---|---|---|
| 配置层 | 默认值、环境变量覆盖、缺 Key 报错 | 真 `.env` 的内容 |
| 接口层 | 状态码 200/422、`detail[0].loc` 路径 | 模型回复内容（不调模型） |
| 端到端（禁区） | —— | 真调模型：费钱、不稳定，单独标记 |

**"如果代码坏了，哪个测试会红"**：把 `Field(min_length=1)` 改成 `min_length=0` → `test_echo_validation` 红；把 `env_prefix` 改错 → `test_env_override` 红。

## W1 周复盘（D7 的另一半）

一周学了很多，**没有回忆等于没学**——周五最后 30 分钟填 `docs/周复盘.md` 三段：

| 段 | 内容 | D1-D7 对应 |
|---|---|---|
| 1. 交付物 | 打勾做了的，列出没完成/挪走的 | 环境+语法 → FastAPI+SSE → Pydantic 配置 → async → 结构化输出 → Tool Calls → 测试 |
| 2. 能脱稿讲清的 | 打勾能讲的，写下讲不清的 | ReAct 循环、Function Calling 原理、为什么必须有 max_steps、为什么重试要带 assistant 原输出 |
| 3. 下一步 | 简历上这周能多写的一行；下周（RAG）第一件事 | —— |

## 局限 / 坑

1. **默认集不碰网络**：不小心 `POST /chat` 就会真花钱——端到端以后用 `pytest -m integration` 单独管；
2. **`Event loop is closed`**：`TestClient(app)` 不写 `with` 就报这个（D4 预告过的坑）；
3. **只收集到 3 个测试**：`testpaths` 配错 / 文件名不是 `test_*.py` / 函数名不是 `test_*`；
4. **`test_missing_key` 没抛异常**：`_env_file=None` 没生效，或 `.env` 里还有 key 救场；
5. **断言 `loc` 不一致**：先打印 `r.json()` 看真实结构再改断言，不要反过来凑；
6. **本课无 conftest/fixtures 自定义**：用的都是内置 `monkeypatch`；测试多了再抽公共 fixture。

## 位置与接口

```text
D3 校验（422/loc）+ D4 async（await/gather）+ D5/D6 工具与重试
        ↓ 全靠手动 curl 验证 —— 不可持续
D7 今天：pytest 9 个测试（config 3 + api 6）全绿、不花钱
        + W1 周复盘（交付物 / 能讲的 / 下一步）
        ↓ "3 秒钟告诉你有没有改坏"
W2 起：改任何代码先跑 uv run pytest 再 commit
```

一句话：**pytest 的价值就一句话——以后改任何代码，3 秒钟告诉你有没有改坏；所以默认集只测不花钱的校验与路由（9 个全绿、零网络），而周复盘补上另一半：不回忆等于没学。**
