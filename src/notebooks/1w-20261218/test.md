# D7 检测题（pytest 测试与周复盘）

建议先合上笔记作答，再对照答案。

## 1. pytest 怎么发现测试？`uv run pytest` 只收集到 3 个时查哪三处？

自动发现三条规则，缺一不可：

```text
文件名   test_*.py        （src/tests/test_config.py、test_api.py）
函数名   test_*           （test_defaults、test_health...）
testpaths = ["src/tests"] （pyproject.toml [tool.pytest.ini_options]）
```

三条都满足，`uv run pytest -v` 才会收集全部 9 个（config 3 + api 6）。只收集到 3 个（只有配置测试）时，按序排查：`testpaths` 是否配错 → 文件名是否带 `test_` 前缀 → 函数名是否以 `test_` 开头。另外 `ModuleNotFoundError: src` 说明不在仓库根目录跑。

一句话：**发现 = 路径 + 文件名 + 函数名三个约定，pytest 靠它们零配置跑全套。**

## 2. `test_missing_key` 为什么用 `_env_file=None`？`pytest.raises` 在断言什么？

```python
def test_missing_key(monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)   # 环境变量里也删掉
    with pytest.raises(ValidationError):
        Settings(_env_file=None)                            # 实例化时无视真 .env
```

两层隔离缺一不可：`delenv` 清环境变量，**`_env_file=None` 关掉 `.env` 文件**——否则仓库根目录真 `.env` 里的 Key 会把 Settings 救活，"缺 Key 必须报错"的断言就失效（测试没抛异常）。`pytest.raises(ValidationError)` 断言的是**必须抛这个异常**：不抛 = fail-fast 失效 = 测试红。

同文件另两个测试：`test_defaults` 断言字段默认值（`deepseek-flash`、官方 base_url），`test_env_override` 用 `monkeypatch.setenv("DEEPSEEK_MODEL", ...)` 断言环境变量 > 默认值（D3 的优先级）。

一句话：**测"必须报错"要先把一切救援路径（环境变量、.env）掐断，`pytest.raises` 才有意义。**

## 3. `test_api.py` 的 6 个测试为什么不花钱？`with TestClient(app)` 的 `with` 为什么不能省？

6 个测试只打**校验层**：

| 测试 | 请求 | 断言 |
|---|---|---|
| `test_health` | `GET /health` | 200 + `{"status":"ok"}` |
| `test_echo_validation` | `POST /echo {"text":""}` | 422，`loc==["body","text"]` |
| `test_echo_nested_validation` | `meta.tags` 给字符串 | 422，`loc==["body","meta","tags"]` |
| 其余 3 个 | `/chat`、`/extract`、`/chat/tools` 传 `{}` | 都是 422 |

空 body 在进业务函数前就被 `Field` 挡下 → **永远不会走到 `await client...create()`** → 不调模型、不花钱、不依赖网络。

`with` 不能省：`TestClient` 必须以 `with TestClient(app) as c:` 形式使用，保证请求在**同一个事件循环**里跑——裸调会在请求结束时关掉事件循环，第二个测试就报 `Event loop is closed`（D4 预告过的坑）。

一句话：**422 挡在模型调用之前，所以默认集免费；`with` 保证事件循环活着，所以测试能连着跑。**

## 4. 断言 `loc` 之前为什么先 `r.json()`？嵌套的 `loc` 长什么样？

```python
def test_echo_nested_validation():
    with TestClient(app) as c:
        r = c.post("/echo", json={"text": "hi", "meta": {"tags": "not-a-list"}})
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["body", "meta", "tags"]
```

`loc` 是**一路到字段的路径**：`body` → 嵌套模型 `meta` → 字段 `tags`。写断言的正确顺序是**先 `print(r.json())` 看真实结构，再改断言**——反过来（先写断言再猜结构）会在字段顺序、detail 下标上反复空转。`detail[0]` 取第一条错误，`type`（`missing`/`string_too_short`）是错误原因，`loc` 是位置。

一句话：**断言跟着真实响应走，不是跟着想象走——`loc` 的嵌套路径本身就是 D3 校验的验收凭证。**

## 5. D7 的周复盘写什么？为什么说"没有回忆等于没学"？

`docs/周复盘.md` 三段：

| 段 | 内容 |
|---|---|
| 1. 交付物 | D1-D7 逐项打勾（环境+语法 → FastAPI+SSE → Pydantic 配置 → async → 结构化输出 → Tool Calls → 测试+复盘），外加没完成/挪走的 |
| 2. 能脱稿讲清的 | 打勾：ReAct 循环、Function Calling 原理、为什么必须有 max_steps、为什么重试要带 assistant 原输出；写下讲不清的 |
| 3. 下一步 | 简历上这周能多写的一行；下周（RAG）第一件事 |

第 2 段四个题目恰好是 W1 的四个核心机制，**"能脱稿讲"是学会的唯一判据**——只读过、跑过，一周后就模糊了，所以必须在遗忘曲线起势时（周五）主动输出一遍。测试管"代码没改坏"，复盘管"脑子没白学"，两者都是 D7 的交付物。

一句话：**pytest 保证 3 秒钟发现改坏的代码，周复盘保证一周的输入变成能脱稿讲的输出——一个防回归，一个防遗忘。**
