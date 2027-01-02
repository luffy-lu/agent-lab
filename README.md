# agent-lab
我的 Agent 学习仓库

## 课程

- 课程手册（D0–D23，W0–W3）：[docs/lessons/README.md](docs/lessons/README.md)

## 每日课程推送

每天 23:00 把第二天的课程推到微信（Server酱）。配置与命令见
[scripts/README.md](scripts/README.md)，密钥放在 `.env` 的 `SERVERCHAN_SENDKEY`。

## W2：手写 RAG

- 实验报告：[docs/rag-report.md](docs/rag-report.md)
- 一份约 100 页的 PDF，经解析、切片、embedding、pgvector 检索后回答问题，并给出来源页码。

```bash
uv sync
# 需要 pgvector 容器在本机 5432，扩展 vector 已建
PYTHONPATH=. uv run python -m src.rag.answer "文档里有什么……"
PYTHONPATH=. uv run python -m src.rag.eval --strategy fixed --k 5
```

## W3：Docker Compose 双服务（草稿，D23 正式整理）

一条命令起 postgres、rabbitmq、ai-api、ai-worker、java-api 五个服务：

```bash
docker compose up -d --build
docker compose ps
```