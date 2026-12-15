| 主题 | 一句话记忆 |
|---|---|
| 类型注解 | `list[float]`、`dict[str, str]`、`X \| None` |
| f-string | `:.2f` `:.1%` `:,` `<6` `>6` `=` 调试 |
| 推导 | `[f(x) for x in xs if cond]`，多层 for 从左到右展开 |
| 解包 | `a, *mid, b`；`*args` 收位置，`**kw` 收关键字 |
| 切片 | `[start:stop:step]`，负步长反向，切片赋值可变长 |
| dataclass | 可变默认值必须 `field(default_factory=list)` |
| 枚举 | `class S(str, Enum)` 可比较、可 JSON 化 |
| 异常 | `raise New from old` 保原因链；`else` 放成功分支 |
| 上下文 | `__exit__` 返回 True 才吞异常 |
| 生成器 | 惰性、只能消费一次；`yield from` 串联 |
| 字典合并 | `{**a, **b}` / `a \| b`，后者覆盖 |
| 排序 | `key=` 只算一次；多级用元组 + 负号；稳定排序可叠加 |
| pathlib | `write_text/read_text` 记得 `encoding="utf-8"` |
| 去重保序 | `list(dict.fromkeys(xs))` |
| json+时间 | `default=` 处理 datetime，`fromisoformat` 回读 |