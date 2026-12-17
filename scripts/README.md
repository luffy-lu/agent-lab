# 每日课程推送（Server酱 → 微信）

每天 23:00 自动把**第二天**的课程全文推到微信。实现只有三块：

- `scripts/push_lesson.py`：找到明天的课程文件，调 Server酱接口
- `.env` 里的 `SERVERCHAN_SENDKEY`：推送密钥
- macOS 的 launchd 定时任务：23:00 触发脚本

## 一次性配置

1. 打开 https://sct.ftqq.com/ ，用**微信扫码登录**
2. 进入「SendKey」页面，复制 `SCT` 开头的密钥
3. 打开仓库根目录的 `.env`，填上：

   ```
   SERVERCHAN_SENDKEY=SCT你的密钥
   ```

4. 发一条测试消息：

   ```bash
   cd ~/ai/agent-lab
   uv run python scripts/push_lesson.py --test
   ```

   微信收到「agent-lab 推送测试」就成功了。

## 手动确认推送内容

```bash
cd ~/ai/agent-lab

# 看今天算出来的"明天"是哪节课，只打印不发送
uv run python scripts/push_lesson.py --dry-run

# 指定日期预览
uv run python scripts/push_lesson.py --date 2026-12-18 --dry-run

# 立刻推送今天的"明天课程"
uv run python scripts/push_lesson.py

# 补推今天及之前的所有课程（按 28KB 自动分批；会消耗多条免费额度）
uv run python scripts/push_lesson.py --catchup
```

## 定时任务（已装好）

- plist：`~/Library/LaunchAgents/com.agentlab.daily-lesson-push.plist`
- 每天 **23:00** 触发（北京时间，本机时区）
- 日志：`/tmp/agentlab-lesson-push.log` 和 `.err.log`

```bash
# 查看状态
launchctl print gui/501/com.agentlab.daily-lesson-push

# 手动跑一次（会真的发消息）
launchctl kickstart -k gui/501/com.agentlab.daily-lesson-push

# 停用
launchctl bootout gui/501/com.agentlab.daily-lesson-push

# 重新启用
launchctl bootstrap gui/501 ~/Library/LaunchAgents/com.agentlab.daily-lesson-push.plist
```

要改时间：编辑 plist 里的 `Hour` / `Minute`，然后 bootout 再 bootstrap。

## 已知边界

- Server酱 Turbo 免费额度 **每天 5 条**，这里一天只发 1 条。
- 机器在 23:00 休眠时会错过；唤醒后 launchd 会补跑（可能延迟到你打开电脑时）。
- 课程文件按 `docs/lessons/D*.md` 里 `- 日期：MM/DD` 那一行匹配。找不到当天课程时会推一条「明日暂无排课」。
- 标题不能带换行；正文支持 Markdown，不支持 HTML。
- SendKey 等价于推送凭证，只放在 `.env`（已 gitignore），不要提交、不要发聊天。
