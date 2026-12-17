# 课程手册（固定格式版）

每天一节，编号 `Dn`，**按日期顺序连续编号**。每个工作日 2h（晚上 20:00–22:00），周末 4h。

## 固定模板（每节都长这样）

```
Why     为什么要学（只读，不写代码）
What    今天要掌握的最小概念集（只读）
通勤读   工作日专属：通勤时读的文档 + 自测问题
How     按 S1 → S2 → S3 顺序做（每步：做什么 / 代码 / 命令 / 预期输出）
Verify  验收命令，逐条跑
Done    打勾清单（没全勾不进下一节）
卡住时   常见报错的解法
```

## 使用规则

1. **一次只打开一节课**，不要往后翻。Why 和 What 只读不敲；通勤读部分在地铁上完成，不占晚上 2h。
2. **严格按 S1→S2→S3 顺序做**，每一步都有"预期输出"。对不上就停下排查，别往下走。
3. 代码必须自己敲（可以复制，但要逐行看懂）；遇到 TODO 先自己写 30 分钟。
4. 卡住先看文末"卡住时"；仍不行再问，问的时候说清楚：哪个 S、什么命令、什么报错。
5. 每节结束 commit：`git commit -m "Dn: 主题"`。
6. 每步标注了用时；超时就先跑通、后理解。

## 课程表（W0–W1：12/11 – 12/20）

| 编号 | 日期 | 主题 | 用时 | 课程文件 | 完成 |
|---|---|---|---|---|---|
| D0 | 12/11 周五 | 起跑准备（装工具、拿 Key、建仓库） | 30min | [D0-prep.md](./D0-prep.md) | ⬜ |
| D1 | 12/12 周六 | 环境与 Python 语法翻译 | 4h | [D1-env-python.md](./D1-env-python.md) | ⬜ |
| D2 | 12/13 周日 | FastAPI 打通到模型（流式 SSE） | 4h | [D2-fastapi-llm.md](./D2-fastapi-llm.md) | ⬜ |
| D3 | 12/14 周一 | Pydantic 与配置 | 2h | [D3-config-pydantic.md](./D3-config-pydantic.md) | ⬜ |
| D4 | 12/15 周二 | async 与并发 | 2h | [D4-async.md](./D4-async.md) | ⬜ |
| D5 | 12/16 周三 | 结构化输出（JSON mode + 校验 + 重试） | 2h | [D5-structured-output.md](./D5-structured-output.md) | ⬜ |
| D6 | 12/17 周四 | 手写 Tool Calls 全流程 | 2h | [D6-tool-calls.md](./D6-tool-calls.md) | ⬜ |
| D7 | 12/18 周五 | pytest 与周复盘 | 2h | [D7-pytest-review.md](./D7-pytest-review.md) | ⬜ |
| D8 | 12/19 周六 | 手写 ReAct 第一版 | 4h | [D8-react-v1.md](./D8-react-v1.md) | ⬜ |
| D9 | 12/20 周日 | ReAct 收口（工具、兜底、演示、README） | 4h | [D9-react-finish.md](./D9-react-finish.md) | ⬜ |

> 课程内容按 W0–W1 逐日清单（12/11–12/20）逐天转换，编号只跟日历走，不跟学习进度走。
> D9 的末尾有 W0–W1 总验收清单，通过后再生成 W2（RAG）的课程。

## 一条贯穿全周的线

```
D1 环境/语法 → D2 HTTP+SSE → D3 配置+校验 → D4 异步 → D5 结构化输出
    → D6 工具调用 → D7 测试 → D8 ReAct 循环 → D9 兜底与收口
```

前六步都在为 D8 的 6 行循环服务：`调模型 → 有 tool_calls 就执行 → 结果回填 → 再调`。
