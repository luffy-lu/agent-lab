# D1 笔记：环境搭建 + Python 语法翻译（15 练习）

## 一句话

D1 不是从零学 Python，而是把已有的 Java 概念**一对一翻译**过去：用 `uv` 把环境跑起来（`pyproject.toml` ≈ `pom.xml`），用 `practice01.py` 的 15 节 assert 练习把词表对上，顺手用 Docker 起好 pgvector。（D0 的起跑准备——DeepSeek Key、装 uv/Docker、`git init`——是本目录的前置。）

## 当天路线（Mermaid）

```mermaid
flowchart TD
    A["D0 起跑（前置）<br/>DeepSeek Key + uv + Docker + git init"] --> B["S1 仓库骨架（20min）<br/>src/{api,agents,tools,tests,notebooks} + __init__.py<br/>.gitignore：.env / .venv / __pycache__ 不入库"]
    B --> C["S2 uv 环境（60min）<br/>uv init --name agent-lab --python 3.12<br/>uv add fastapi uvicorn openai ... → .venv/ + uv.lock<br/>.env.example 提交，.env 填真 Key"]
    C --> D["S3 语法翻译（90min）<br/>practice01.py 15 节，每节 assert 自检<br/>uv run python ... → 无输出、退出码 0"]
    D --> E["S4 Docker 起 pgvector（30min）<br/>pgvector/pgvector:pg17<br/>CREATE EXTENSION vector（\\dx 可见）"]
    E --> F["S5 README 环境步骤 + commit<br/>'D1: 环境搭建 + Python 语法练习'"]
```

## 当天路线（纯文本）

```text
D0（前置）：DeepSeek Key、uv、Docker、git init agent-lab
    ↓
S1 仓库骨架：mkdir src/{api,agents,tools,tests,notebooks} + __init__.py
            .gitignore 挡住 .env / .venv / __pycache__（密钥不进仓库）
    ↓
S2 uv 环境：uv init --name agent-lab --python 3.12
           uv add fastapi "uvicorn[standard]" openai pydantic-settings pytest httpx
           → pyproject.toml + uv.lock + .venv/
           .env.example 提交、.env 填真 Key，git check-ignore -v .env 验证被忽略
    ↓
S3 语法练习：practice01.py 15 节，assert 自检 → 无输出、退出码 0
    ↓
S4 pgvector：docker run -d --name pgvector pgvector/pgvector:pg17
           → docker exec ... psql -c "CREATE EXTENSION vector"（免装本机 psql）
    ↓
S5 README 写"别人能照着装"的步骤 → git commit
```

## 环境四件套

| 工具 / 文件 | Java 对应 | 作用 |
|---|---|---|
| `uv` | SDKMAN + venv + pip + pip-tools | 一条命令管 Python 版本、虚拟环境、依赖、锁文件 |
| `pyproject.toml` | `pom.xml` | 依赖清单；`uv.lock` 是锁文件（≈ `pom` + 锁定版本） |
| `.venv/` | 本地 `target/` | 每项目独立依赖目录，不污染系统 Python |
| `.env` / `.gitignore` | 同名惯例 | `.env.example` 提交、`.env` 填真 Key 且被 git 忽略 |

Docker 侧当天只做一件事：`pgvector/pgvector:pg17` 容器 + `CREATE EXTENSION IF NOT EXISTS vector`，验证 `\dx` 输出里有 `vector`。

## 15 个语法练习（practice01.py）

| # | 主题 | 一句话记忆 |
|---|---|---|
| 1 | 变量与类型注解 | `list[float]`、`dict[str, str]`、`X \| None`（3.10+ 写 `int \| None`） |
| 2 | f-string | `:.2f` `:.1%` `:,` `<6` `>6` `08.3f`；`f"{score=}"` 调试语法 |
| 3 | 推导 | `[f(x) for x in xs if cond]`；多层 `for` 从左到右展开；反转字典重复值被后者覆盖 |
| 4 | 解包与 `*args` | `a, *mid, b`；`*values` 收位置参数，其后的 `ndigits` 变 keyword-only |
| 5 | 切片 | `[start:stop:step]`，负步长反向；切片赋值长度可变；`lst[:]` 浅拷贝 |
| 6 | dataclass | 可变默认值必须 `field(default_factory=list)`；`frozen/slots/order/repr=False` |
| 7 | 枚举 | `class S(str, Enum)` 可比较、可 JSON 化；`IntEnum` 直接和整数比 |
| 8 | 异常 | `raise New from old` 保原因链；`else` 放成功分支；父类可捕获子类 |
| 9 | 上下文 | `__exit__` 返回 True 才吞异常；`@contextmanager` 用 try/else/finally 包 `yield` |
| 10 | 生成器 | 惰性、只能消费一次；`yield from` 串联多个迭代器 |
| 11 | 字典合并 | `{**a, **b}` / `a \| b` 后者覆盖；`\|=` 原地；跨 `**` 重复键 → `TypeError` |
| 12 | 排序 | `key=` 只算一次；多级排序用元组 + 负号；稳定排序可二次叠加等价多级 |
| 13 | pathlib | `write_text/read_text` 记得 `encoding="utf-8"`；`stem/suffix/with_suffix/glob` |
| 14 | 去重保序 | `list(dict.fromkeys(xs))` 一行保序；按 key 去重用 dict 推导；`set` 会丢顺序 |
| 15 | json + datetime | `default=` 处理 datetime，`fromisoformat` 回读；naive 与 aware 不能比较 |

## 关键代码：三处最容易写错的地方

```python
# ① dataclass 可变默认值：不能直接写 tags: list[str] = []
@dataclass
class Job:
    name: str
    tags: list[str] = field(default_factory=list)   # 每个实例独立一份
    _cache: dict = field(default_factory=dict, repr=False, compare=False)

j1, j2 = Job("a"), Job("b")
j1.tags.append("x")
assert j2.tags == []                                # 关键：没有共享同一个 list

# ② 异常原因链 + 成功分支
except ValueError as e:
    raise ValidationError("age", f"not an int: {raw!r}") from e   # e.__cause__ 保留
else:
    if not 0 <= age <= 150:
        raise ValidationError("age", "out of range")

# ③ 生成器：惰性 + 只能消费一次
g = batch(range(3), 2)
assert list(g) == [[0, 1], [2]]
assert list(g) == []                                # 第二次已耗尽
assert list(itertools.islice((i * i for i in itertools.count()), 4)) == [0, 1, 4, 9]
```

## Java → Python 对照表

| Java | Python |
|---|---|
| `List<String>` | `list[str]` |
| `HashMap<String, Object>` | `dict` |
| `@Data class User` | `@dataclass class User` |
| `try-with-resources` | `with open(...) as f:` |
| `stream().filter().map()` | 列表推导 / 生成器 |
| `CompletableFuture` | `async/await`（单线程事件循环） |
| Maven `pom.xml` | `pyproject.toml` + `uv.lock` |
| `null` | `None` |
| `this` | `self`（必须显式写在方法参数里） |

## 局限/坑

1. **类型注解运行时不校验**：`def f(x: int) -> str` 传错类型照样跑——注解只给人/IDE 看，运行时校验要 Pydantic（D5）；
2. **没有 `package` 声明语句**：目录就是包，靠 `__init__.py` 空文件占位；
3. **`async/await` 是单线程事件循环，不是多线程**：今天只对词表，不问"为什么 async 更快"——D4 专讲；
4. **隐式共享/拷贝**：dataclass 可变默认值、`lst[:]` 浅拷贝、`set()` 去重丢序——三处都以"副本/顺序"为坑；
5. **pathlib 不写 `encoding="utf-8"`**：非 UTF-8 locale 下读写中文会乱码；
6. **naive 与 aware datetime 直接比较 → `TypeError`**：`datetime.now()` 无时区，`datetime.now(timezone.utc)` 有；
7. **今天只是把词表对上**：环境能跑、15 节 assert 能过就算达成，不碰框架、不做项目。

一句话：**D1 用 uv 把"SDKMAN+venv+pip"压成一条命令，用 15 节 assert 把 Java 概念翻译成 Python 词表——环境三件套（uv / pyproject / .env）管"能跑"，dataclass 默认值、`raise from`、生成器一次性这几个坑管"跑对"。**
