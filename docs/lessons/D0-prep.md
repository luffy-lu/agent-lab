# D0 · 起跑准备（30 分钟）

- 日期：12/11 周五晚
- 用时：30 分钟
- 改动：新建仓库 `agent-lab`
- 前置：无

## Why（只读）

明天开始每天都要写代码。环境没装好，第一步就会卡半小时，热情掉一半。今晚只做"把工具装上、把仓库建好"，不学任何知识。

## What（只读）

- DeepSeek 开放平台：注册、充值、拿 API Key
- `uv`：Python 的包管理器（等价于 Java 的 Maven）
- Docker：后面跑 pgvector 用
- Git 仓库：所有代码只有一个根目录

## How

### S1（10 分钟）拿 API Key

1. 打开 https://platform.deepseek.com/ ，注册并登录
2. 充值 50 元（够本课程全程用，`deepseek-flash` 很便宜）
3. 左侧「API Keys」→ 创建新 Key
4. 复制 Key（`sk-` 开头），存进密码管理器

**预期**：手里有一个 Key，**不要**发到聊天、截图、写进代码。

### S2（10 分钟）装 uv 和 Docker

macOS：

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
# 开一个新终端，让 PATH 生效
uv --version
```

Docker：装 Docker Desktop（https://www.docker.com/products/docker-desktop/），启动后：

```bash
docker ps
```

**预期**：`uv --version` 打印版本号；`docker ps` 打印表头（空列表也行），不报 "Cannot connect to the Docker daemon"。

### S3（10 分钟）建仓库

```bash
mkdir -p ~/ai && cd ~/ai
git init agent-lab
cd agent-lab
printf '# agent-lab\n\nAI Agent 学习仓库（Java 全栈转行计划）\n' > README.md
git add README.md && git commit -m "chore: init"
```

**预期**：`git log --oneline` 有一条 `chore: init`。

## Verify

```bash
uv --version
docker ps
cd ~/ai/agent-lab && git log --oneline -1
```

## Done

- [ ] DeepSeek Key 已创建并存好
- [ ] `uv --version` 有输出
- [ ] `docker ps` 不报错
- [ ] `~/ai/agent-lab` 已 git init 且有一次初始提交

## 卡住时

| 现象 | 解决 |
|---|---|
| `uv: command not found` | 开一个新终端；或执行 `source $HOME/.local/bin/env` |
| Docker 报 daemon 未启动 | 先打开 Docker Desktop，等鲸鱼图标变绿再 `docker ps` |
| `git` 提示要先配置用户 | `git config --global user.name "你的名字"`、`git config --global user.email "邮箱"` |
| 不想买 Docker 也行 | 后面 pgvector 也可以换成本地 PostgreSQL 安装包，但第一步先用 Docker 最省事 |
