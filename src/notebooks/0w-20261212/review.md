# D1 复习：环境与 Python 语法翻译

## 一、今天解决什么问题

D0 只做准备（拿 DeepSeek Key、装 uv/Docker、`git init`），D1 才真正动手。核心判断是：**AI 生态主语言是 Python，但不需要从头学一门语言**——Java 已有的概念一对一翻译过去即可。今天刻意不碰框架、不做项目，达成标准只有两条：

1. 环境能跑：`uv run python -c "import fastapi, openai"` 输出 `ok`，pgvector 容器在跑、`vector` 扩展已建；
2. 15 个语法点能写：`uv run python src/notebooks/0w-20261212/practice01.py` 无 assert 失败、退出码 0。

用 `uv` 的理由：它同时管 Python 版本、虚拟环境、依赖和锁文件，等价的 Java 组合是「SDKMAN + venv + pip + pip-tools」，但一条命令搞定。

## 二、环境：uv 三件事 + 密钥纪律

| 步骤 | 命令 | 产物 |
| --- | --- | --- |
| 初始化 | `uv init --name agent-lab --python 3.12`（已有 pyproject 就跳过，别在子目录再跑） | `pyproject.toml` |
| 装依赖 | `uv add fastapi "uvicorn[standard]" openai pydantic-settings python-dotenv pytest httpx` | `uv.lock` + `.venv/` |
| 运行 | `uv run python ...`（命令前不加 `uv run` 就会 `ModuleNotFoundError`） | 走虚拟环境 |

密钥纪律：`.env.example`（占位 Key）提交，`.env`（真 Key）不提交——`git check-ignore -v .env` 应输出 `.gitignore` 规则。目录骨架用 `touch src/**/__init__.py` 建包（**目录就是包，没有 `package` 声明语句**），`.gitignore` 挡住 `__pycache__/`、`.venv/`、`.env`。

数据库侧：`docker run -d --name pgvector -e POSTGRES_PASSWORD=postgres -p 5432:5432 pgvector/pgvector:pg17`，再 `docker exec ... psql -c "CREATE EXTENSION IF NOT EXISTS vector;"`——用 `docker exec` 免装本机 psql。

## 三、15 节练习怎么分组记

```text
A 组 类型与字符串：  1 类型注解 · 2 f-string
B 组 集合操作：      3 推导 · 4 解包/*args · 5 切片 · 11 字典合并 · 14 去重保序
C 组 数据建模：      6 dataclass · 7 枚举
D 组 控制流：        8 异常 · 9 with 上下文 · 10 生成器
E 组 工具箱：        12 排序 · 13 pathlib · 15 json+datetime
```

几个高频判定：

```python
assert f"{93.4567:.2f}" == "93.46"        # f-string 格式化
assert f"{0.8732:.1%}" == "87.3%"
first, *middle, last = [1, 2, 3, 4, 5]    # 解包：middle == [2, 3, 4]
flat = [x for row in nested for x in row] # 多层 for 从左到右展开
assert list(dict.fromkeys([3, 1, 3, 2])) == [3, 1, 2]   # 去重保序
```

排序的稳定技巧：多级排序既可以用 `key=lambda r: (-r["score"], r["age"])`（负号模拟降序），也可以"先按次要键排、再按主要键排"两次——稳定排序保证后者等价于多级 `key`。

## 四、最易错的四个点

```python
# ① dataclass 可变默认值：必须 field(default_factory=list)，否则所有实例共享一个 list
tags: list[str] = field(default_factory=list)

# ② raise ... from 保留原因链；else 只在没抛异常时执行
except ValueError as e:
    raise ValidationError("age", f"not an int: {raw!r}") from e   # e.__cause__ is ValueError

# ③ 生成器惰性且只能消费一次
g = batch(range(3), 2); assert list(g) == [[0, 1], [2]]; assert list(g) == []

# ④ with 的 __exit__ 返回 True 才吞异常；默认 return False = 异常继续上抛
```

| 坑 | 现象 | 修法 |
| --- | --- | --- |
| `tags: list[str] = []` | 所有实例共享同一列表 | `field(default_factory=list)` |
| `set(xs)` 去重 | 顺序丢失 | `list(dict.fromkeys(xs))` |
| `lst[:]` 拷贝 | 只是浅拷贝，嵌套层仍共享 | 深层要用 `copy.deepcopy`（按需） |
| pathlib 不写 encoding | 中文乱码 | `write_text(..., encoding="utf-8")` |
| naive/aware 比较 | `TypeError` | 统一加 `timezone.utc` |

## 五、Java 对照与验证路径

| Java | Python |
| --- | --- |
| `List<String>` / `HashMap` | `list[str]` / `dict` |
| `@Data class User` | `@dataclass class User` |
| `try-with-resources` | `with open(...) as f:` |
| `stream().filter().map()` | 列表推导 / 生成器 |
| `CompletableFuture` | `async/await`（单线程，D4 再讲） |
| `pom.xml` | `pyproject.toml` + `uv.lock` |

验证四连（全过才算 Done）：

```bash
uv run python -c "import fastapi, openai; print('ok')"          # ok
uv run python src/notebooks/0w-20261212/practice01.py           # 退出码 0
docker exec -it pgvector psql -U postgres -c "\dx"              # 有 vector
git check-ignore -v .env                                        # 命中 .gitignore
```

## 六、边界与纪律

- **注解不校验**：类型注解运行时是裸的，挡错类型要等 Pydantic（D5）——今天写注解是给 IDE 和后来者看的；
- **今天不问 async**：`async/await` 是单线程事件循环不是多线程，"为什么更快"留给 D4；
- **练习脚本无输出即通过**：assert 失败先打印中间值排查，别急着改 assert；
- **D0 内容一笔带过**：Key、uv、Docker、仓库都是 D1 的前置，本目录真正产出是骨架、`uv` 环境、`practice01.py`、pgvector 容器。

一句话：**D1 把 Java 词表翻译成 Python：uv 压缩环境四件事，15 节 assert 覆盖类型/集合/建模/控制流/工具五组——记住 dataclass 默认值、`raise from`、生成器一次性、`set` 丢序这四个坑，翻译就不算白做。**
