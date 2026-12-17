# D1 · 环境与 Python 语法翻译（W0 周六，4h）

- 日期：12/12 周六
- 用时：4h
- 改动：仓库骨架、`uv` 环境、`practice01.py`、pgvector 容器
- 前置：D0 完成

## Why（只读）

AI 生态的主语言是 Python，你不需要"从头学一门语言"，只需要把你已有的 Java 概念**一对一翻译**过去。今天不碰框架、不做项目，目标是：环境能跑、15 个语法点能写。

为什么用 `uv`：它同时管 Python 版本、虚拟环境、依赖和锁文件，等价的 Java 组合是「SDKMAN + venv + pip + pip-tools」，但一条命令搞定。

## What（只读）

1. **虚拟环境**：每个项目一个独立依赖目录（`.venv/`），不污染系统 Python。
2. **`pyproject.toml`**：项目依赖清单（≈ `pom.xml`），`uv.lock` 是锁文件。
3. **Python 与 Java 的核心差异**：
   - 没有 `package` 声明语句，**目录就是包**
   - 类型注解**运行时不校验**（需要 Pydantic，D5 会讲）
   - `async/await` 是单线程事件循环，不是多线程
4. **`.env` / `.gitignore`**：密钥不进仓库。

## How

### S1（20 分钟）建目录骨架

```bash
cd ~/ai/agent-lab
mkdir -p src/api src/agents src/tools src/notebooks/0w-20261212 src/tests static docs
touch src/__init__.py src/api/__init__.py src/agents/__init__.py src/tools/__init__.py src/tests/__init__.py
```

再建这些空文件（后面几天会填）：

```bash
touch src/config.py src/llm.py src/api/main.py src/api/routes_chat.py \
      src/agents/react.py src/tools/registry.py src/tools/builtin.py
```

`.gitignore` 写入：

```gitignore
# Python
__pycache__/
*.pyc
.venv/
venv/

# 密钥
.env

# OS / IDE
.DS_Store
.vscode/
.idea/
```

```bash
git add .gitignore
git commit -m "chore: 仓库骨架"
```

**预期**：`git status` 干净（空文件不会被 git 记录，正常）。

### S2（60 分钟）uv 环境 + 项目依赖

如果仓库还没有 `pyproject.toml`：

```bash
uv init --name agent-lab --python 3.12
```

> 已经有 `pyproject.toml` 就跳过这步。**不要**在子目录里再跑 `uv init`。

安装依赖：

```bash
uv add fastapi "uvicorn[standard]" openai pydantic-settings python-dotenv pytest httpx
```

**预期**：生成 `pyproject.toml` 的 `[project].dependencies`、`uv.lock`、`.venv/`。验证：

```bash
uv run python -c "import fastapi, openai, pydantic_settings; print('ok')"
```

创建 `.env.example`（要提交）和 `.env`（不提交）：

```bash
cat > .env.example <<'EOF'
DEEPSEEK_API_KEY=sk-your-key-here
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-flash
EOF

cp .env.example .env
# 用编辑器打开 .env，把 DEEPSEEK_API_KEY 换成 D0 拿到的真实 Key
```

```bash
git check-ignore -v .env     # 应该输出 .gitignore 规则
```

### S3（90 分钟）Python 语法翻译：15 个练习

新建 `src/notebooks/0w-20261212/practice01.py`。每个练习用 `assert` 自检，跑起来不报错算过。

```bash
uv run python src/notebooks/0w-20261212/practice01.py
```

| # | 练什么 | 要求 |
|---|---|---|
| 1 | 变量与类型注解 | `name: str`、`age: int`、`scores: list[float]`，`assert isinstance(scores[0], float)` |
| 2 | f-string | 格式化小数两位、百分比、千分位、对齐；`assert f"{score:.2f}" == "93.46"` |
| 3 | 列表推导 | 用一行把 `[1,2,3,4]` 变成平方列表 |
| 4 | 字典推导 | 把 `["a","bb","ccc"]` 变成 `{词: 长度}` |
| 5 | 解包与 `*args` | 函数接受任意个参数求和；`a, *rest = [1,2,3]` |
| 6 | 切片 | 取前 3 个、取后 2 个、倒序 |
| 7 | `dataclass` | 定义 `User(name, email, tags=[])`，注意用 `field(default_factory=list)` |
| 8 | 枚举 | 用 `Enum` 定义 `Status.OPEN/CLOSED` |
| 9 | 异常 | 自定义 `InsufficientBalance(Exception)` 并 `raise` |
| 10 | `with` 上下文 | 用 `with open(...)` 读写一个临时文件 |
| 11 | 生成器 | 写一个 `def evens(n): yield ...`，`assert list(evens(6)) == [0,2,4]` |
| 12 | 字典合并 | `{**a, **b}` 合并，b 覆盖 a |
| 13 | 排序 | `sorted(users, key=lambda u: u.age, reverse=True)` |
| 14 | pathlib | `Path(__file__).parent` 定位同目录文件 |
| 15 | json + datetime | `json.dumps`/`json.loads`；`datetime.now().isoformat()` |

**Java 对照（随手贴墙上）**

| Java | Python |
|---|---|
| `List<String>` | `list[str]` |
| `HashMap<String,Object>` | `dict` |
| `@Data class User` | `@dataclass class User` |
| `try-with-resources` | `with open(...) as f:` |
| `stream().filter().map()` | 列表推导 / 生成器 |
| `CompletableFuture` | `async/await`（但单线程） |
| Maven `pom.xml` | `pyproject.toml` + `uv.lock` |
| `null` | `None` |
| `this` | `self`（必须显式写在方法参数里） |

**预期**：脚本无输出、无报错退出（0）。

### S4（30 分钟）Docker 起 pgvector

```bash
docker run -d --name pgvector \
  -e POSTGRES_PASSWORD=postgres \
  -p 5432:5432 \
  pgvector/pgvector:pg17
```

等几秒，然后：

```bash
docker exec -it pgvector psql -U postgres -c "CREATE EXTENSION IF NOT EXISTS vector;"
docker exec -it pgvector psql -U postgres -c "\dx"
```

**预期**：第二条命令的输出里有一行 `vector`。

> 用 `docker exec` 而不是本地 `psql`，可以免装客户端。

### S5（30 分钟）README + 提交

在 `README.md` 写一段「环境搭建」（让未来的你或别人照着能装起来）：

- 需要的工具：Python 3.12、uv、Docker
- `uv sync` 装依赖
- `cp .env.example .env` 并填 Key
- 启动 pgvector 的那条 `docker run`

```bash
git add -A
git commit -m "D1: 环境搭建 + Python 语法练习"
```

## Verify

```bash
cd ~/ai/agent-lab

# 依赖能导入
uv run python -c "import fastapi, openai; print('ok')"

# 语法练习通过
uv run python src/notebooks/0w-20261212/practice01.py

# vector 扩展存在
docker exec -it pgvector psql -U postgres -c "\dx"
```

## Done

- [ ] `uv run python -c "import fastapi, openai; print('ok')"` 输出 ok
- [ ] `practice01.py` 跑通、无 assert 失败
- [ ] `.env` 被 git 忽略，`.env.example` 已提交
- [ ] pgvector 容器在跑，`vector` 扩展已建
- [ ] README 里的环境步骤别人能照着装
- [ ] 已 commit

## 卡住时

| 现象 | 解决 |
|---|---|
| `ModuleNotFoundError: No module named 'fastapi'` | 命令前加 `uv run`，或先 `uv sync` |
| `uv init` 报已存在项目 | 跳过，仓库已经有 `pyproject.toml` |
| 端口 5432 被占用 | `docker run` 改 `-p 5433:5432`，后面连接串也改 5433 |
| 容器起不来 | `docker logs pgvector` 看报错；或删掉重建 `docker rm -f pgvector` |
| `psql` 命令不存在 | 用上面 `docker exec` 的写法，不依赖本机 psql |
| 练习里 assert 失败 | 打印中间值排查，别急着改 assert |

> 一句提醒：今天只是"把词表对上"，不要在这种状态下去问"为什么 async 更快"——D4 专门讲。
