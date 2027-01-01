# D1 检测题（环境与 Python 语法翻译）

建议先合上笔记作答，再对照答案。

## 1. `uv` 等价于哪套 Java 工具的组合？`.env` 和 `.env.example` 的提交纪律是什么？

**`uv` ≈ SDKMAN + venv + pip + pip-tools**：一条命令同时管 Python 版本、虚拟环境（`.venv/`）、依赖安装和锁文件。

| 文件 | 提交？ | 作用 |
|---|---|---|
| `pyproject.toml` | 提交 | 依赖清单，≈ `pom.xml` |
| `uv.lock` | 提交 | 锁文件，保证别人装出同版本 |
| `.env.example` | 提交 | 占位 Key（`sk-your-key-here`），告诉别人要填什么 |
| `.env` | **不提交** | 真 Key；`.gitignore` 挡住，用 `git check-ignore -v .env` 验证 |

配套纪律：运行 Python 一律 `uv run python ...`（否则 `ModuleNotFoundError`）；已有 `pyproject.toml` 就别再 `uv init`。

一句话：**uv 管装、pyproject 管清单、uv.lock 管版本、.env 管秘密——前三个进仓库，最后一个绝不进。**

## 2. dataclass 里 `tags: list[str] = []` 为什么不能写？正确写法和判定？

**不能写：所有实例会共享同一个 list 对象**——可变默认值在类定义时只创建一次。

```python
@dataclass
class Job:
    name: str
    tags: list[str] = field(default_factory=list)           # 每实例新建，不能写 = []
    _cache: dict = field(default_factory=dict, repr=False, compare=False)

j1, j2 = Job("a"), Job("b")
j1.tags.append("x")
assert j2.tags == []        # 关键判定：j2 没有被 j1 污染
assert "_cache" not in repr(j1)          # repr=False 不进字符串表示
assert j1 != Job("a")                    # compare=False 不参与相等比较
```

`field()` 的三个开关各管一件事：`default_factory` 给每实例新建可变默认值，`repr=False` 藏字段，`compare=False` 不参与 `==`/排序。

一句话：**可变默认值必须 `field(default_factory=...)` 每实例新建——这一条是 dataclass 唯一必记的坑。**

## 3. 写出下列断言的结果，并解释多层推导的展开顺序。

```python
nums = range(1, 21)
evens_sq = [n * n for n in nums if n % 2 == 0]
assert evens_sq[:4] == [4, 16, 36, 64]

nested = [[1, 2], [3], [4, 5]]
flat = [x for row in nested for x in row]
assert flat == [1, 2, 3, 4, 5]

flip = {v: k for k, v in {"dd": 2, "bb": 2}.items()}
```

- `evens_sq[:4]` → `[4, 16, 36, 64]`：先 `if n % 2 == 0` 过滤再平方（推导里 `if` 在 `for` 后面、表达式前面）；
- `flat` → `[1, 2, 3, 4, 5]`：**多层 `for` 从左到右展开**，等价于两层嵌套循环，外层 `row`、内层 `x`；
- `flip` → `{2: "bb"}`：字典推导**重复值被后者覆盖**，反转映射会丢键。

再补两个常用判定：`f"{93.4567:.2f}" == "93.46"`、`f"{0.8732:.1%}" == "87.3%"`、`f"{1234567:,}" == "1,234,567"`。

一句话：**推导的 `for/if` 按书写顺序从左到右执行，反转字典靠后者覆盖——顺序错了结果就错。**

## 4. `raise ... from` 和 `else` 分别解决什么？`with` 的 `__exit__` 返回什么才吞异常？

```python
except ValueError as e:
    raise ValidationError("age", f"not an int: {raw!r}") from e
else:
    if not 0 <= age <= 150:
        raise ValidationError("age", "out of range")
finally:
    pass    # 一定执行，放清理
```

| 结构 | 作用 |
|---|---|
| `raise New from old` | 保留**原因链**：新异常的 `__cause__` 指向旧异常，排查时能看到原始 `ValueError` |
| `else` | **try 没抛异常时**才跑——把"成功分支"和"可能失败的取值"分开，`except` 只兜真正要兜的 |
| `finally` | 无论成败都执行，放关闭连接/释放资源 |
| `__exit__` 返回值 | **True = 吞掉异常**，False/None = 异常继续向上抛（默认行为） |

判定：`except AppError` 能接住 `ValidationError`（父类捕获子类）；`e.__cause__` 是 `isinstance(..., ValueError)`。

一句话：**`from` 留线索、`else` 放成功、`finally` 做清理、`__exit__` 返回 True 才捂住异常。**

## 5. 生成器的两个特性是什么？列表去重保序的写法？pathlib 读写为什么必须写 encoding？

```python
# 生成器：惰性 + 只能消费一次
g = batch(range(3), 2)
assert list(g) == [[0, 1], [2]]
assert list(g) == []                                   # 第二次已耗尽
assert list(itertools.islice((i * i for i in itertools.count()), 4)) == [0, 1, 4, 9]   # 无限流也能取前 4 个

# 去重保序
assert list(dict.fromkeys([3, 1, 3, 2, 1, 5])) == [3, 1, 2, 5]
assert sorted(set([3, 1, 3, 2])) == [1, 2, 3]          # set 丢顺序

# pathlib
p.write_text("line1\n", encoding="utf-8")
assert p.read_text(encoding="utf-8").splitlines() == ["line1"]
```

- **生成器**：`yield` 每次只产出一个值、调用时才计算（惰性）；耗尽后再 `list()` 得到 `[]`——要复用必须重建或转成 list；
- **去重保序**：`list(dict.fromkeys(xs))` 利用"字典键唯一 + 插入序保留"（3.7+）；`set` 做到唯一但**顺序不保证**；按业务键去重用 `{r["id"]: r for r in records}.values()`；
- **encoding**：`write_text/read_text` 默认编码随系统 locale 而变，非 UTF-8 环境下中文会乱码——固定 `encoding="utf-8"` 消除环境差异。

一句话：**生成器一次性、`dict.fromkeys` 保序去重、pathlib 写死 utf-8——三个都是"默认行为不可靠，显式声明才稳"。**
