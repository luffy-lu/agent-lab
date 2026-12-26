# D23 · 前端接入 + W3 全链路验收与报告（W3 周日，4h）

- 日期：1/3 周日
- 用时：4h
- 改动：`java-api/src/main/resources/static/index.html`、`.../static/deep-chat.js`、`docs/rag-report.md`、`README.md`、`docs/周复盘.md`
- 前置：D22 的 `docker compose up -d --build` 已能让 `/api/health` 返回 ok，curl 能上传并问答

## Why（只读）

后端闭环已经通了，但用户不会用 curl 聊天。今天只做最后一段接线：**用开源 Deep Chat 组件做聊天框，自己只写登录、上传、轮询三个小表单**。不要自己实现消息气泡/滚动/Markdown 渲染，也不要引入 Next.js 改写前端——W3 的目标是闭环，不是 UI 工程。

验收的终点不是"页面能开"，而是：

```
打开 http://localhost:8080
→ 注册/登录
→ 上传 PDF，状态 READY
→ Deep Chat 里提问
→ 页面显示带 [n] 和来源页码的回答
```

再补上 W3 的数字报告和周复盘。今天不要重做 W2 的 eval，也不要偷偷换 eval 题目。

## What（只读）

1. **Deep Chat** 是一个 MIT 开源、可注入的 Web Component（本课固定 `deep-chat@2.5.1`）。它的默认请求体是 `{"messages":[{"role":"user","text":"..."}]}`，响应只看 `{"text":"..."}`。
2. **静态页面放 Spring Boot 的 `src/main/resources/static/`**，和 `/api/**` 同源，不需要 CORS，也不需要另起一个前端容器。
3. **token 存在 localStorage**；登录成功后给 Deep Chat 设置 `connect.headers.Authorization = Bearer <token>`。
4. **上传是异步任务**：页面提交 PDF → 轮询 `GET /api/documents/{id}` → READY 后才能在聊天里问。
5. **证据页命中率只是自动代理指标**：`citation_page_hit_rate` 和 W3 人工抽检要分开写；`with_citation` 只统计"有引用格式"。
6. **W3 的局限要写进报告**：单一用户/文档隔离还只在 Java 查询层；没有配额/计费；没有流式；Rerank 让成本上升；20 题样本小。

## How

### S1（25 分钟）把 Deep Chat 放进来，不用自己写聊天 UI

```bash
cd ~/ai/agent-lab
mkdir -p java-api/src/main/resources/static
cd /tmp
npm pack deep-chat@2.5.1
tar -xzf deep-chat-2.5.1.tgz
cp package/dist/deepChat.bundle.js ~/ai/agent-lab/java-api/src/main/resources/static/deep-chat.js
ls -lh ~/ai/agent-lab/java-api/src/main/resources/static/deep-chat.js
```

**预期**：文件约 378KB。它是自注册的 Web Component（`customElements.define("deep-chat", ...)`）；**不要在本课里升级版本**，版本变更可能改接口。

新建 `java-api/src/main/resources/static/index.html`：

```html
<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Agent Lab · RAG</title>
  <script type="module" src="/deep-chat.js"></script>
  <style>
    :root { color-scheme: light; }
    body { margin: 0; background: #f4f6f8; color: #1f2937; font: 15px/1.6 system-ui, -apple-system, sans-serif; }
    main { max-width: 900px; margin: 0 auto; padding: 24px 16px 48px; }
    h1 { font-size: 22px; margin: 0 0 4px; }
    .muted { color: #6b7280; font-size: 13px; }
    .card { background: #fff; border: 1px solid #e5e7eb; border-radius: 12px; padding: 16px; margin-top: 16px; }
    label { display: block; margin-top: 10px; font-size: 13px; }
    input { width: 100%; box-sizing: border-box; padding: 9px 10px; margin-top: 4px; border: 1px solid #d1d5db; border-radius: 8px; font: inherit; }
    button { margin-top: 12px; padding: 9px 14px; border: 0; border-radius: 8px; background: #2563eb; color: #fff; font: inherit; cursor: pointer; }
    button.secondary { background: #6b7280; margin-left: 8px; }
    button:disabled { opacity: .5; cursor: wait; }
    #auth-message { margin-top: 12px; color: #b91c1c; min-height: 22px; }
    #upload-status { margin-top: 10px; font-size: 13px; white-space: pre-wrap; }
    deep-chat { display: block; width: 100%; height: 60vh; margin-top: 16px; border-radius: 12px; overflow: hidden; }
  </style>
</head>
<body>
<main>
  <h1>Agent Lab · RAG</h1>
  <p class="muted">上传 PDF → Java 业务层鉴权/入队 → Python 摄入 → 混合检索 + rerank → 带出处回答</p>

  <section id="auth-panel" class="card">
    <form id="auth-form">
      <label>用户名
        <input id="username" name="username" autocomplete="username" required minlength="3" maxlength="32" pattern="[A-Za-z0-9_.-]+">
      </label>
      <label>密码
        <input id="password" name="password" type="password" autocomplete="current-password" required minlength="6" maxlength="100">
      </label>
      <button type="submit" name="action" value="login">登录</button>
      <button type="submit" name="action" value="register" class="secondary">注册新账号</button>
    </form>
    <div id="auth-message" role="alert"></div>
  </section>

  <section id="app-panel" hidden>
    <div class="card">
      <span class="muted">当前用户：<strong id="user-label"></strong></span>
      <button id="logout-btn" class="secondary" type="button">退出登录</button>
      <hr style="border:0;border-top:1px solid #e5e7eb;margin:14px 0">
      <label>上传 PDF 并摄入
        <input id="file" type="file" accept=".pdf,application/pdf">
      </label>
      <button id="upload-btn" type="button">上传并摄入</button>
      <div id="upload-status" aria-live="polite"></div>
    </div>
    <deep-chat id="chat"></deep-chat>
  </section>
</main>

<script>
  const $ = (id) => document.getElementById(id);
  const TOKEN_KEY = "agentlab_token";
  const USER_KEY = "agentlab_user";
  const authPanel = $("auth-panel");
  const appPanel = $("app-panel");
  const chat = $("chat");

  function setAuthMessage(text) { $("auth-message").textContent = text || ""; }

  async function request(url, options = {}) {
    const response = await fetch(url, options);
    let data = null;
    try { data = await response.json(); } catch (_) { /* non-JSON error */ }
    if (response.status === 401 && localStorage.getItem(TOKEN_KEY)) {
      logout();
      throw new Error("登录已过期，请重新登录");
    }
    if (!response.ok) {
      throw new Error((data && (data.detail || data.message || data.error)) || `HTTP ${response.status}`);
    }
    return data;
  }

  async function connectChat(token) {
    await customElements.whenDefined("deep-chat");
    chat.connect = {
      url: `${location.origin}/api/chat`,
      method: "POST",
      headers: { Authorization: `Bearer ${token}` },
    };
  }

  function showApp(username, token) {
    $("user-label").textContent = username;
    authPanel.hidden = true;
    appPanel.hidden = false;
    connectChat(token).catch((e) => setAuthMessage(e.message));
  }

  function logout() {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(USER_KEY);
    location.reload();
  }

  $("logout-btn").addEventListener("click", logout);

  $("auth-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    setAuthMessage("");
    const action = event.submitter ? event.submitter.value : "login";
    const username = $("username").value.trim();
    const password = $("password").value;
    try {
      const data = await request(`/api/auth/${action}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username, password }),
      });
      localStorage.setItem(TOKEN_KEY, data.token);
      localStorage.setItem(USER_KEY, username);
      showApp(username, data.token);
    } catch (error) {
      setAuthMessage(error.message);
    }
  });

  async function pollDocument(id) {
    const statusBox = $("upload-status");
    for (let i = 0; i < 90; i++) {
      const doc = await request(`/api/documents/${id}`, {
        headers: { Authorization: `Bearer ${localStorage.getItem(TOKEN_KEY)}` },
      });
      statusBox.textContent = `状态：${doc.status}${doc.pages ? `，页数：${doc.pages}` : ""}${doc.chunkCount ? `，chunks：${doc.chunkCount}` : ""}${doc.error ? `\n错误：${doc.error}` : ""}`;
      if (doc.status === "READY" || doc.status === "FAILED") return;
      await new Promise((resolve) => setTimeout(resolve, 1500));
    }
    statusBox.textContent += "\n等待超时，仍可手动刷新页面查看状态。";
  }

  $("upload-btn").addEventListener("click", async () => {
    const file = $("file").files[0];
    const statusBox = $("upload-status");
    if (!file) { statusBox.textContent = "请先选择一个 PDF 文件。"; return; }
    const form = new FormData();
    form.append("file", file);
    statusBox.textContent = "上传中……";
    try {
      const doc = await request("/api/documents", {
        method: "POST",
        headers: { Authorization: `Bearer ${localStorage.getItem(TOKEN_KEY)}` },
        body: form,
      });
      statusBox.textContent = `已入队：${doc.filename}（${doc.status}）`;
      await pollDocument(doc.id);
    } catch (error) {
      statusBox.textContent = `上传失败：${error.message}`;
    }
  });

  const savedToken = localStorage.getItem(TOKEN_KEY);
  if (savedToken) showApp(localStorage.getItem(USER_KEY) || "", savedToken);
</script>
</body>
</html>
```

### S2（40 分钟）重建镜像，用浏览器走通 UI

新增了 `resources/static`，必须重建 Java 镜像（`docker compose up -d` 不会自动重新编译 jar）：

```bash
cd ~/ai/agent-lab
docker compose build java-api
docker compose up -d java-api
docker compose logs --tail 30 java-api
```

打开 <http://localhost:8080>：

1. 点"注册新账号"（用户名 3–32 位字母/数字/`_.-`，密码 ≥6 位）；
2. 在页面上上传 `data/rag/source.pdf`；
3. 等待状态 `READY`，再在 Deep Chat 里问一个文档里能回答的问题；
4. 确认回答里有 `[n]`，且下方列出 `p.x–y` 的来源页码。

**S2 判据**：刷新页面，登录态还在；聊天能出结果。如果上传后在页面显示 `FAILED`，看 `docker compose logs ai-worker`。

### S3（35 分钟）只修阻断问题，不扩需求

按顺序排查：

1. 浏览器 DevTools 的 Network：`/api/auth/login` 200 吗？
2. `/api/documents` 返回 202 吗？轮询状态是否到 READY？
3. `/api/chat` 返回 200 吗？响应 JSON 里有没有 `text`？
4. 如果 Deep Chat 显示错误，但 `/api/chat` 用 curl 正常：八成是 `chat.connect` 没设置/401；重登录一次看 Network。

**不要今天做**：SSE 流式、Markdown 后处理、暗黑模式、会话历史同步、配额、上传进度条动画。它们全部推 W4/W5，或者不做。

**S3 判据**：能不看终端，在页面上完成 "上传 → READY → 提问 → 看到引用"。

### S4（50 分钟）把 W3 的数字写进 `docs/rag-report.md`

在现有报告末尾追加 `## W3：混合检索、Rerank 与引用`。你当前的自动指标（20 条可回答）应能和这组对上/交代差异：

| 方法 | 配置 | Recall@5（题目级） |
|---|---|---:|
| vector | semantic，top-5 | 0.800（16/20） |
| BM25 | jieba，top-5 | 0.950（19/20） |
| hybrid | vector+BM25，RRF k=60，候选 20 | 0.950（19/20） |
| hybrid + rerank | 候选 30，bge-reranker-v2-m3-int8 | 1.000（20/20） |

把这些**写清配置和限制**：

```markdown
## W3：混合检索、Rerank 与引用

### 配置
- chunk：semantic；embedding：bge-small-zh-v1.5（512 维）
- 候选：各 20 / rerank 前 30；RRF k=60；top_k=5
- reranker：BAAI/bge-reranker-v2-m3-int8（约 0.57GB，本地 CPU）
- eval：同一套 25 题，20 条可回答 + 5 条无答案；指标为题目级 Recall@5

### 结果
| 方法 | Recall@5 | 备注 |
|---|---:|---|
| vector | 0.800 (16/20) | W2 semantic baseline |
| BM25 | 0.950 (19/20) | jieba.lcut_for_search |
| hybrid (RRF) | 0.950 (19/20) | vector 20 + bm25 20，k=60 |
| hybrid + rerank | 1.000 (20/20) | candidates=30；candidates 10/20 时仍是 0.95 |

### 引用评测
- with_citation：`<有引用格式的题数>/20`
- citation_page_hit_rate（引用来源页覆盖 gold page）：`<数字>`
- 人工抽检：`<10 条里 x 条引用支持结论>`；发现的问题：`<...>`
- 注意：citation_page_hit_rate 不是答案正确率，也不是严格引用准确率；20 题样本太小。

### 结论与限制
- 融合后的候选量/rerank 成本增加；1.000 不能外推到其他 PDF。
- 上传文档后没有按用户过滤检索（业务层已经做了鉴权，但全局索引尚未做租户隔离）。
- W4：同一 eval 下做延迟/成本指标和 3 分钟演示；不再新增检索功能。
```

**S4 判据**：报告里既有数字，也有样本/配置/限制；没有把 20 题 100% 当"通用效果"。

### S5（40 分钟）README + W3 周复盘

根 `README.md` 加一节：

````markdown
## 项目一：双服务 RAG（W3）

一条命令起 PostgreSQL(pgvector) + RabbitMQ + FastAPI + Spring Boot：

```bash
docker compose up -d --build
# 打开 http://localhost:8080
```

- Java 业务层：注册/登录、PDF 上传、RabbitMQ 异步摄入、文档状态、聊天代理
- FastAPI：`/rag/ask`，混合检索（BM25 + 向量 + RRF）+ 本地 rerank，返回带引用来源的回答
- 每周评测记录：[docs/rag-report.md](docs/rag-report.md)
````

`docs/周复盘.md` 末尾追加 W3（W1/W2 不删）：

```markdown
## W3 周复盘（12/28–1/3）
1. 交付物：混合检索 / rerank / 上传异步摄入 / 双服务 compose / Deep Chat
2. 能脱稿讲清：BM25 与向量的差异、RRF、rerank 的候选池、引用的定义、鉴权链路
3. 简历能多写的一行：<用数字写，如 RRF+rerank recall@5 0.8→1.0、双服务 compose 一键起>
4. 最大坑：<填你真实遇到的>
5. 下周第一件事：记录 P95 延迟/单次成本 + 3 分钟演示
```

### S6（50 分钟）W3 总验收、录 1 分钟屏、提交

按下面的清单打勾，**9 项做到 6 项即可进 W4**；做不到的先写进报告的限制，不要熬夜补。

```bash
cd ~/ai/agent-lab
docker compose ps
curl -s http://localhost:8080/api/health
git status --short
docker compose down
git add -A
git commit -m "D23: Deep Chat frontend and W3 wrap-up"
```

**W3 总验收**

- [ ] `docker compose up -d --build` 后 `postgres` / `rabbitmq` / `ai-api` 健康，`java-api` 起来
- [ ] 注册 → 登录 → 上传 PDF → `documents.status=READY` 的异步链路通
- [ ] 浏览器 <http://localhost:8080> 能聊天并看到带 `[n]` 和页码的回答
- [ ] 有 vector / BM25 / hybrid / rerank 同 eval 的对比数字
- [ ] 有一个引用评测数字 + 10 条人工抽检结论
- [ ] `docs/rag-report.md`、README、W3 周复盘已更新
- [ ] 无 token 的 `/api/chat`、`/api/documents` 返回 401
- [ ] 能说明至少 3 个局限：租户隔离、成本/延迟、20 题样本
- [ ] 已 commit，`docker compose down` 后数据卷保留

**30 秒面试话术（按真实数字改）**：

> 我把 W2 的 RAG 做成了双服务：FastAPI 负责切片、embedding、BM25+向量 RRF 混合检索和本地 rerank；Spring Boot 负责注册登录、PDF 上传、RabbitMQ 异步摄入和聊天代理。用同一套 25 题，向量 Recall@5 是 0.8，混合检索 0.95，加 rerank 到 1.0（20 条可回答题，样本小）。Docker Compose 一条命令把 PostgreSQL/pgvector、RabbitMQ 和两个服务起起来，前端用开源 Deep Chat 接上；上传后 Java 入队，worker 消费并更新状态，前端才能提问。

## Verify

```bash
cd ~/ai/agent-lab
docker compose ps
curl -s http://localhost:8080/api/health
curl -s -X POST http://localhost:8080/api/chat -H 'content-type: application/json' \
  -d '{"messages":[{"role":"user","text":"hi"}]}' -o /dev/null -w '%{http_code}\n'
# 预期 401

uv run pytest -q
```

## Done

- [ ] `index.html` 和 Deep Chat 资源在 `java-api/src/main/resources/static/`
- [ ] 重建 java-api 后，浏览器可完成注册/上传/READY/问答
- [ ] 回答有 `[n]` 与来源页码
- [ ] `docs/rag-report.md` 有 W3 配置/结果/引用评测/限制
- [ ] README 有 compose 启动与页面地址
- [ ] W3 周复盘已填
- [ ] W3 总验收 ≥6/9
- [ ] `docker compose down` 后 git 状态干净并已 commit

## 卡住时

| 现象 | 解决 |
|---|---|
| 8080 页面 404 | 确认文件在 `java-api/src/main/resources/static/`，而且重建了镜像：`docker compose build java-api && docker compose up -d java-api` |
| 页面样式很丑/聊天框空白 | Deep Chat 的 `<script type="module" src="/deep-chat.js">` 是否加载（Network 200）；版本是否还是 2.5.1；是否忘了复制 bundle 到 static |
| 登录成功但聊天 401 | `chat.connect.headers.Authorization` 是否设置；token 是否过期；重登录 |
| 上传后一直转圈 | 看 `/api/documents/{id}` 状态和 `docker compose logs ai-worker`；90 次轮询在 2 分多钟后超时；大文件可多等 |
| `/api/chat` 返回 200 但聊天框报错 | 看 JSON 是否有 `text`；我们的 `ChatReply` 字段是 text；Network 里确认响应内容 |
| 重载后 token 还在但接口 401 | 24 小时过期或密钥改变（例如从本地默认换成了 compose 的 `APP_JWT_SECRET`）；清 localStorage：DevTools Application → Local Storage → 删除 `agentlab_token` |
| 上传成功但模型回答旧文档/其他 doc | 检索没按用户/文档过滤，会查全部 chunks；这是 W3 已知局限；可以在回答里核对来源页码，或清理旧 doc_id 的 rag_chunks |
| 录屏时答案太长 | 换一个事实型问题，别现场改 UI；W4 再录 3 分钟 |
