# D9 检测题（ReAct 加固）

建议先合上笔记作答，再对照答案。

## 1. D9 相对 D8 加固了什么？四个兜底分别拦什么坏情况？

D8 只有"registry 返回错误字符串"一道防线。D9 补齐为**四个兜底 + max_steps + 两步任务 + README 从零验证**：

| # | 坏情况 | 拦截方式 | 回填字符串 |
|---|---|---|---|
| ① | 未知工具 / 参数错误 | `run_tool`（D8 已有） | `未知工具：xxx` 等 |
| ② | 工具超时 | `wait_for(to_thread(run_tool), 10s)` | `工具执行超时（10s）` |
| ③ | 结果为空 | `str(result).strip()` 判空 | `（工具返回空结果）` |
| ④ | 重复调同一工具同参数 | `signature == last_signature` | `检测到重复调用…已停止。` |

统一哲学：全部降级成字符串，`run()` 永远返回 `str`，不抛异常。

一句话：**D9 把"工具会出事"当成常态——四道闸门把每种坏事都变成模型读得懂的一句话。**

## 2. `two_step.py` 的两步任务是什么？预期 trace 长什么样？判据是什么？

任务：`run("查一下北京今天的天气，并根据天气给我推荐一个活动", verbose=True)`——先 `get_weather` 查天气，再把结果交给 `lookup_activity` 推荐活动。

```text
[step 1] call get_weather({"city": "北京"}) -> 晴，18°C
[step 2] call lookup_activity({"weather": "晴"}) -> 去公园散步或骑行
[step 3] 最终回答
北京今天晴，气温 18°C，适合去公园散步或骑行。
```

判据：**trace 里出现两次不同工具的调用**（顺序可能不同），且第 2 步参数来自第 1 步结果——模型完成了信息串联。只调一个工具或直接口头编天气，都不算过。

一句话：**单步验证"会调工具"，两步验证"会接龙"——参数从上一步的 result 里来，这才是 Agent。**

## 3. 重复调用检测和超时兜底的实现细节与局限是什么？

**重复检测**：每次执行前算 `signature = (工具名, 参数)`，与 `last_signature`（**只存上一次**）比较，相同就 `return "检测到重复调用（同样的工具和参数），已停止。"`。局限：交替调 A、B、A 不算重复（不误杀，但也拦不住绕圈）；同工具不同参数连续调不触发。

**超时**：`await asyncio.wait_for(asyncio.to_thread(run_tool, name, args), timeout=TOOL_TIMEOUT)`（`TOOL_TIMEOUT = 10`），`TimeoutError` 时 `result = "工具执行超时（10s）"`。为什么要 `to_thread`：`run_tool` 是同步函数，直接调会卡死事件循环。局限：**Python 无法真正取消已在跑的线程**——`wait_for` 只是不再等它，线程可能还在后台跑完。

一句话：**重复检测只防原地打转，超时只是"不等了"——两个兜底都是降级而非根治，但足够让循环体面收场。**

## 4. `MAX_STEPS` 怎么验证生效？超限返回什么？

临时把 `MAX_STEPS` 改成 `1`，跑两步任务：

```bash
PYTHONPATH=. uv run python src/notebooks/1w-20261220/two_step.py
# 达到最大步数 1 仍未完成，请缩小任务。
```

测完**改回 6**。要点：超限返回的是**明确文案**（`达到最大步数 {MAX_STEPS} 仍未完成，请缩小任务。`），不是抛异常、不是空字符串——调用方拿到的永远是一个可展示的 `str`。为什么必须有：模型可能反复调同一工具或永不给最终答案，没有上限就是死循环 + 烧钱。

一句话：**步数上限用 1 一测便知——返回文案而不是异常，是"护栏"与"报错"的区别。**

## 5. D9 的 README 从零验证怎么做？W1 总验收的通过线是什么？

流程（**先 commit 再 clone**，否则拿到旧代码）：

```text
git commit → clone 到 ~/ai/agent-lab-check → cp .env.example .env（填 Key）
→ uv sync → uv run pytest -q → uv run uvicorn src.api.main:app --port 8010
→ 另开终端验证 /health、/docs、/static/chat.html
```

README 至少包含：项目一句话、环境要求、安装、`.env` 配置、启动命令、接口列表（`/chat`、`/chat/stream`、`/extract`、`/chat/tools`、`/batch`）、测试命令、ReAct 运行命令。

W1 总验收共 **9 项**（新机器 30 分钟跑起来、流式打字、extract 失败率 < 20%、`/chat/tools` 查天气、**手写 ReAct 完成两步工具任务**、trace 可读、pytest 全绿 ≥ 9 个测试、日志与周复盘、脱稿讲清 ReAct/Function Calling/为什么必须有 max_steps），**做到 7 项即可进 W2（RAG）**，不用完美。

一句话：**README 的检验标准是"新机器 30 分钟跑起来"，W1 的过关线是九项中过七项——两步 ReAct 是其中的硬指标。**
