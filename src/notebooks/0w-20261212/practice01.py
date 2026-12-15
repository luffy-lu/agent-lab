# 1.变量与类型注解
from typing import Optional

name: str = "元宝"
age: int = 18
scores: list[float] = [88.5, 92.0]
meta: dict[str, str] = {"env": "dev"}
maybe: Optional[int] = None          # 3.10+ 也可写 int | None

def greet(who: str, times: int = 1) -> str:
    return f"hi {who} " * times

assert greet("a", 2) == "hi a hi a "
assert isinstance(scores[0], float)
assert maybe is None
print(greet(name), age, meta)


# 2.f-string
# 格式化小数、百分比、千分位、对齐、调试输出
name, score, ratio = "小明", 93.4567, 0.8732

assert f"{score:.2f}" == "93.46"
assert f"{ratio:.1%}" == "87.3%"
assert f"{1234567:,}" == "1,234,567"
assert f"{'左':<6}|" == "左     |"        # 中文宽度按字符算
assert f"{42:>6}" == "    42"
assert f"{3.14159:08.3f}" == "0003.142"
# 3.8+ 调试语法，等价于 f"score={score!r}"
assert f"{score=}" .startswith("score=")
print(f"{name} 得分 {score:.2f}（{ratio:.1%}）")

# 3 · 列表与字典推导
# 任务：筛选平方、构造映射、反转字典、展平嵌套。
nums = range(1, 21)
evens_sq = [n * n for n in nums if n % 2 == 0]
assert evens_sq[:4] == [4, 16, 36,64]

words = ["apple", "bb", "ccc", "dd"]
len_map = {w: len(w) for w in words}
assert len_map["ccc"] == 3

flip = {v: k for k, v in len_map.items()}      # 重复值会被后者覆盖
assert flip[2] == "dd"

nested = [[1, 2], [3], [4, 5]]
flat = [x for row in nested for x in row]
assert flat == [1, 2, 3, 4, 5]

# 集合推导 + 条件表达式
odd_set = {n for n in nums if n % 2}
assert len(odd_set) == 10
labels = ["even" if n % 2 == 0 else "odd" for n in range(4)]
assert labels == ["even", "odd", "even", "odd"]

# 练习 4 · 解包与 *args
# 任务：星号解包、可变位置参数 + keyword-only 参数。
first, *middle, last = [1, 2, 3, 4, 5]
assert (first, middle, last) == (1, [2, 3, 4], 5)

head, *tail = "abc"
assert head == "a" and tail == ["b", "c"]

(a, b), (c, d) = (1, 2), (3, 4)
assert a + b + c + d == 10

def summarize(*values: float, ndigits: int = 2) -> dict[str, float]:
    if not values:
        return {"count": 0, "sum": 0.0, "avg": 0.0}
    total = sum(values)
    return {
        "count": len(values),
        "sum": round(total, ndigits),
        "avg": round(total / len(values), ndigits),
    }

assert summarize(1, 2, 3)["avg"] == 2.0
assert summarize()["count"] == 0
assert summarize(1, 2, ndigits=1)["avg"] == 1.5

# ndigits 是 keyword-only，位置传参会报错
try:
    assert summarize(1, 2, ndigits=1)["avg"] == 2
except (AssertionError) as e:   # 换成你期望的类型
    pass
else:
    raise TypeError(f"应该报错，但没报")

# 练习 5 · 切片
# 任务：步长、负索引、反向、切片赋值、浅拷贝
s = "0123456789"
assert s[::-1] == "9876543210"
assert s[2:5] == "234"
assert s[-3:] == "789"
assert s[::3] == "0369"
assert s[8:2:-2] == "864"
assert s[:] == s

lst = list(range(10))
lst[2:5] = ["x"]                 # 长度可变
assert lst == [0, 1, "x", 5, 6, 7, 8, 9]

copy = lst[:]                    # 浅拷贝，改副本不影响原列表
copy.append(99)
assert len(lst) == 8

del lst[0:2]
assert lst[0] == "x"

# 练习 6 · dataclass 默认值与 field(default_factory=...)
# 任务：验证可变默认值不共享，认识 frozen / slots / repr=False。
from dataclasses import dataclass, field

@dataclass
class Job:
    name: str
    tags: list[str] = field(default_factory=list)          # 不能用 []
    retries: int = 3
    _cache: dict = field(default_factory=dict, repr=False, compare=False)

j1, j2 = Job("a"), Job("b")
j1.tags.append("x")
j1._cache["k"] = 1

assert j2.tags == []                     # 关键：没有共享同一个 list
assert j1 != j2                          # _cache 不参与比较
assert "_cache" not in repr(j1)
assert j1 == Job("a", tags=["x"])         # tags 参与比较

@dataclass(frozen=True, slots=True, order=True)
class Point:
    x: int
    y: int

p = Point(1, 2)
assert Point(1, 2) < Point(1, 3)
try:
    p.x = 9
except Exception as e:
    assert type(e).__name__ == "FrozenInstanceError"


# 练习 7 · 枚举
# 任务：str 混入的枚举、按值查找、可比较、可 JSON 序列化。
from enum import Enum, IntEnum

class Status(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"

assert Status("running") is Status.RUNNING
assert Status.PENDING == "pending"                  # str 混入才成立
assert Status.PENDING.value == "pending"
assert [s.value for s in Status] == ["pending", "running", "done"]

import json
assert json.dumps({"s": Status.DONE}) == '{"s": "done"}'   # str 子类可直接序列化

class Level(IntEnum):
    LOW = 1
    HIGH = 2

assert Level.LOW < Level.HIGH
assert Level.LOW == 1

# 3.11+ 有 StrEnum，行为同上但更语义化

# 练习 8 · 异常与自定义异常
# 任务：异常层级、raise ... from、else / finally、捕获自定义异常。
class AppError(Exception):
    """业务异常基类"""

class ValidationError(AppError):
    def __init__(self, field: str, msg: str):
        super().__init__(f"{field}: {msg}")
        self.field = field

def parse_age(raw: str) -> int:
    try:
        age = int(raw)
    except ValueError as e:
        raise ValidationError("age", f"not an int: {raw!r}") from e
    else:
        if not 0 <= age <= 150:
            raise ValidationError("age", "out of range")
        return age
    finally:
        pass          # 一定会执行，适合放清理逻辑

assert parse_age("30") == 30

try:
    parse_age("abc")
except ValidationError as e:
    assert e.field == "age"
    assert isinstance(e.__cause__, ValueError)      # raise from 保留了原因链
else:
    raise AssertionError("应该抛异常")

try:
    parse_age("999")
except AppError:                                     # 父类可捕获子类
    pass


# 练习 9 · with 上下文管理器
# 任务：类实现 __enter__/__exit__，再用 @contextmanager 写一个计时器。
import time
from contextlib import contextmanager

class Managed:
    def __init__(self):
        self.closed = False
    def __enter__(self):
        return self
    def __exit__(self, exc_type, exc, tb):
        self.closed = True
        return False          # False = 不吞异常

m = Managed()
with m as h:
    assert h is m
assert m.closed

try:
    with Managed():
        raise RuntimeError("boom")
except RuntimeError:
    pass                      # __exit__ 返回 False，异常继续向上抛

@contextmanager
def timer(label: str = "block"):
    t0 = time.perf_counter()
    try:
        yield
    except Exception:
        print(f"[{label}] failed in {time.perf_counter() - t0:.4f}s")
        raise
    else:
        print(f"[{label}] ok in {time.perf_counter() - t0:.4f}s")

with timer("sleep"):
    time.sleep(0.01)

# 练习 10 · 生成器 yield
# 任务：分批产出、yield from 串联、惰性求值。
def batch(iterable, size: int):
    if size <= 0:
        raise ValueError("size must be > 0")
    buf = []
    for item in iterable:
        buf.append(item)
        if len(buf) >= size:
            yield buf
            buf = []
    if buf:
        yield buf

assert list(batch(range(7), 3)) == [[0, 1, 2], [3, 4, 5], [6]]
assert list(batch([], 3)) == []

def chain(*iters):
    for it in iters:
        yield from it

assert list(chain([1, 2], (3,), "45")) == [1, 2, 3, "4", "5"]

def count_up(n):
    i = 0
    while i < n:
        yield i      # 产出 i，暂停
        i += 1       # 下次从这里继续

print(list(count_up(3)))

# 惰性：无限流也能取前 N 个
import itertools
gen = (i * i for i in itertools.count())
assert list(itertools.islice(gen, 4)) == [0, 1, 4, 9]

# 生成器只能消费一次
g = batch(range(3), 2)
assert list(g) == [[0, 1], [2]]
assert list(g) == []

# 练习 11 · * 解包合并字典
# 任务：{**a, **b}、a | b、原地 |=、函数调用解包。
base = {"host": "localhost", "port": 8000, "debug": False}
override = {"port": 9000, "workers": 4}

merged = {**base, **override}          # 后者覆盖前者
assert merged["port"] == 9000
assert merged["workers"] == 4
assert base["port"] == 8000            # 原字典不变

merged2 = base | override              # 3.9+
assert merged2 == merged

base |= {"debug": True}                # 原地更新
assert base["debug"] is True

def connect(**kw):
    return kw

cfg = connect(**{"host": "h"}, **{"retries": 3})
assert cfg == {"host": "h", "retries": 3}

try:
    connect(**{"a": 1}, **{"a": 2})    # 跨 ** 重复键 → TypeError
except TypeError:
    pass

# 练习 12 · 排序 key=lambda
# 任务：单键、多级（含升降序混合）、稳定性、itemgetter。
rows = [
    {"name": "alice", "score": 91, "age": 23},
    {"name": "bob",   "score": 95, "age": 31},
    {"name": "carol", "score": 87, "age": 27},
]

by_score = sorted(rows, key=lambda r: r["score"], reverse=True)
assert [r["name"] for r in by_score] == ["bob", "alice", "carol"]

# 多级：分数降序 + 年龄升序（用负号模拟降序）
multi = sorted(rows, key=lambda r: (-r["score"], r["age"]))
assert multi[0]["name"] == "bob"

# 稳定排序：先按次要键排，再按主要键排，结果等价
tmp = sorted(rows, key=lambda r: r["age"])
stable = sorted(tmp, key=lambda r: r["score"], reverse=True)
assert stable == by_score

from operator import itemgetter
assert sorted(rows, key=itemgetter("score"))[0]["name"] == "carol"

words = ["Banana", "apple", "Cherry"]
assert sorted(words, key=str.lower) == ["apple", "Banana", "Cherry"]

nums = [3, 1, 2]
nums.sort()                       # 原地，返回 None
assert nums == [1, 2, 3]

# 练习 13 · pathlib 读写文件
# 任务：创建目录、写/追加/读、路径属性、glob。用临时目录避免污染。
from pathlib import Path
import tempfile

with tempfile.TemporaryDirectory() as td:
    root = Path(td)
    p = root / "logs" / "app.log"
    p.parent.mkdir(parents=True, exist_ok=True)      # 递归建目录

    p.write_text("line1\nline2\n", encoding="utf-8")
    assert p.read_text(encoding="utf-8").splitlines() == ["line1", "line2"]

    with p.open("a", encoding="utf-8") as f:         # 追加
        f.write("line3\n")

    lines = [ln.rstrip("\n") for ln in p.open(encoding="utf-8")]
    assert lines == ["line1", "line2", "line3"]

    assert p.name == "app.log"
    assert p.stem == "app"
    assert p.suffix == ".log"
    assert p.with_suffix(".md").name == "app.md"
    assert p.exists() and p.stat().st_size > 0

    (root / "a.txt").touch()
    assert [x.name for x in root.glob("*.txt")] == ["a.txt"]
    assert p.parent == root / "logs"

# 练习 14 · 列表去重保序
# 任务：手写保序去重，对比 dict.fromkeys，处理不可哈希元素。
def dedup(seq):
    seen = set()
    out = []
    for x in seq:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out

items = [3, 1, 3, 2, 1, 5]
assert dedup(items) == [3, 1, 2, 5]
assert list(dict.fromkeys(items)) == [3, 1, 2, 5]    # 3.7+ 一行版
assert items == [3, 1, 3, 2, 1, 5]                   # 不改原列表

# 不可哈希元素：按某个键去重
records = [{"id": 1}, {"id": 2}, {"id": 1}]
uniq = list({r["id"]: r for r in records}.values())
assert len(uniq) == 2

# 对比：set 会丢顺序
assert sorted(set(items)) == [1, 2, 3, 5]

# 练习 15 · json 与 datetime
# 任务：序列化 datetime、反序列化、时间加减、格式化与解析。
import json
from datetime import datetime, timezone, timedelta

now = datetime.now(timezone.utc)
payload = {"event": "deploy", "ts": now, "tags": ["prod"]}

def enc(o):
    if isinstance(o, datetime):
        return o.isoformat()
    raise TypeError(f"not serializable: {type(o)}")

s = json.dumps(payload, default=enc, ensure_ascii=False, indent=2)
back = json.loads(s)

assert back["event"] == "deploy"
assert back["ts"] == now.isoformat()

parsed = datetime.fromisoformat(back["ts"])      # 3.7+ 支持 ISO 8601
assert parsed == now

later = now + timedelta(hours=8)
assert later > now
assert (later - now).total_seconds() == 28800

assert now.strftime("%Y-%m-%d") == now.date().isoformat()
dt = datetime.strptime("2026-12-13 08:30", "%Y-%m-%d %H:%M")
assert dt.year == 2026 and dt.minute == 30

# 常见坑：naive 与 aware 不能直接比较
try:
    datetime.now() > now
except TypeError:
    pass



