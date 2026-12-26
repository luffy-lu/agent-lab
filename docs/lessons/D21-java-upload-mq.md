# D21 · Java 业务层 2/2：上传、MQ 异步摄入、问答代理（W3 周五，2h）

- 日期：1/1 周五
- 备注：元旦照常 2h，不加量
- 用时：2h
- 改动：`java-api/src/main/java/com/agentlab/document/**`、`chat/**`、`config/RabbitConfig.java`
- 前置：D20 完成；RabbitMQ、Python API、Python worker 能启动

## Why（只读）

今天把 Java 层和 Python 层接起来：

```
POST /api/documents (multipart)
  → Java 保存 uploads/<uuid>.pdf
  → documents 插一行 QUEUED
  → RabbitMQ: {"document_id":"<uuid>"}
  → Python worker 解析/embed/入库，更新 PROCESSING → READY

POST /api/chat {"messages":[...]}
  → Java 取最新一条 user 文本 → FastAPI /rag/ask
  → 返回 {text, sources}（text 就是 Deep Chat 认的字段）
```

关键不是"能调通一次"，而是责任清楚：**Java 决定谁能上传、任务什么时候入队；Python 只做重活并回报状态。** 今天结束，你可以用三条 curl 走通"注册 → 上传 → 等 READY → 问答"，D23 只需把页面接上。

## What（只读）

1. **`MultipartFile`** 上传，限制 `.pdf` 和 20MB；文件名不能信，最终文件名用 UUID。
2. **先落盘、再入队**：先存 `uploads/<document_id>.pdf`，再插 `documents` 行，再发 RabbitMQ；Java 与 Python 用同一个 `UPLOAD_DIR` 约定。
3. **消息最小化**：队列里只发 `{"document_id":"..."}`，不塞 PDF 二进制、不塞用户密码。
4. **状态查询**：`GET /api/documents/{id}` 按当前用户过滤，返回 `QUEUED / PROCESSING / READY / FAILED`、页数、chunk 数、错误。
5. **Deep Chat 的默认请求**是 `{"messages":[{"role":"user","text":"..."}]}`，响应要 `{"text":"..."}`；Java 在这里做协议适配，不污染 Python API。
6. **安全边界**：`/api/chat` 和 `/api/documents/**` 都在 AuthFilter 后；上游 AI 地址来自配置，不写死到代码里。

## 通勤读（不占晚上 2h）

| 时段 | 读什么 | 读到能回答 |
|---|---|---|
| 上午 | [Hello-Agents 第 8 章](https://datawhalechina.github.io/hello-agents/#/chapter8/第八章%20记忆与检索) 的 8.4.3–8.4.4 | 智能文档问答怎样做权限/隔离？为什么只做“检索增强”不等于产品化？ |
| 下午 | [Spring AMQP 官方文档](https://docs.spring.io/spring-amqp/reference/) 的 "Sending Messages" 与 "Receiving Messages" 概览 | `RabbitTemplate.convertAndSend` 和 `@RabbitListener` 各在哪一侧？消息转换器负责什么？ |

## How

### S1（15 分钟）声明队列

新建 `java-api/src/main/java/com/agentlab/config/RabbitConfig.java`：

```java
package com.agentlab.config;

import org.springframework.amqp.core.Queue;
import org.springframework.amqp.core.QueueBuilder;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

@Configuration
public class RabbitConfig {
    public static final String INGEST_QUEUE = "rag.ingest";

    @Bean
    public Queue ingestQueue() {
        return QueueBuilder.durable(INGEST_QUEUE).build();
    }
}
```

> 队列和 D19 Python worker 的 `QUEUE = "rag.ingest"` 必须是同一个名字，且 durable。Spring Boot 的 RabbitAdmin 会自动声明这个队列。

### S2（35 分钟）上传接口和文档状态

新建 `java-api/src/main/java/com/agentlab/document/DocumentView.java`：

```java
package com.agentlab.document;

public record DocumentView(
        String id,
        String filename,
        String status,
        Integer pages,
        Integer chunkCount,
        String error
) {
}
```

新建 `DocumentService.java`：

```java
package com.agentlab.document;

import com.agentlab.config.RabbitConfig;
import org.springframework.amqp.rabbit.core.RabbitTemplate;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.web.multipart.MultipartFile;
import org.springframework.web.server.ResponseStatusException;

import java.io.IOException;
import java.io.InputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.util.List;
import java.util.Locale;
import java.util.UUID;

@Service
public class DocumentService {
    private final JdbcTemplate jdbc;
    private final RabbitTemplate rabbit;
    private final String uploadDir;

    public DocumentService(JdbcTemplate jdbc, RabbitTemplate rabbit,
                           @Value("${app.upload-dir}") String uploadDir) {
        this.jdbc = jdbc;
        this.rabbit = rabbit;
        this.uploadDir = uploadDir;
    }

    public DocumentView upload(MultipartFile file, String username) {
        if (file == null || file.isEmpty()) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "file is empty");
        }
        String filename = file.getOriginalFilename() == null
                ? "upload.pdf" : file.getOriginalFilename();
        filename = filename.replace('\\', '/');
        filename = filename.substring(filename.lastIndexOf('/') + 1);
        if (!filename.toLowerCase(Locale.ROOT).endsWith(".pdf")) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "only .pdf is supported");
        }
        if (file.getSize() > 20L * 1024 * 1024) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "file exceeds 20MB");
        }

        UUID id = UUID.randomUUID();
        Path target = Path.of(uploadDir).resolve(id + ".pdf");
        try {
            Files.createDirectories(target.getParent());
            try (InputStream in = file.getInputStream()) {
                Files.copy(in, target, StandardCopyOption.REPLACE_EXISTING);
            }
        } catch (IOException e) {
            throw new ResponseStatusException(HttpStatus.INTERNAL_SERVER_ERROR, "cannot save file");
        }

        long userId = userId(username);
        jdbc.update(
                "INSERT INTO documents (id, user_id, filename, status) VALUES (?, ?, ?, 'QUEUED')",
                id, userId, filename);
        try {
            String message = "{\"document_id\":\"" + id + "\"}";
            rabbit.convertAndSend(RabbitConfig.INGEST_QUEUE, message);
        } catch (RuntimeException e) {
            jdbc.update(
                    "UPDATE documents SET status = 'FAILED', error = ?, updated_at = now() WHERE id = ?",
                    "queue publish failed", id);
            throw new ResponseStatusException(HttpStatus.INTERNAL_SERVER_ERROR, "cannot enqueue document");
        }
        return new DocumentView(id.toString(), filename, "QUEUED", null, null, null);
    }

    public DocumentView get(UUID id, String username) {
        List<DocumentView> rows = jdbc.query(
                "SELECT id, filename, status, pages, chunk_count, error "
                        + "FROM documents WHERE id = ? AND user_id = ?",
                (rs, rowNum) -> new DocumentView(
                        rs.getObject("id").toString(),
                        rs.getString("filename"),
                        rs.getString("status"),
                        rs.getObject("pages", Integer.class),
                        rs.getObject("chunk_count", Integer.class),
                        rs.getString("error")),
                id, userId(username));
        if (rows.isEmpty()) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "document not found");
        }
        return rows.get(0);
    }

    private long userId(String username) {
        Long id = jdbc.queryForObject(
                "SELECT id FROM app_user WHERE username = ?", Long.class, username);
        if (id == null) {
            throw new ResponseStatusException(HttpStatus.UNAUTHORIZED, "unknown user");
        }
        return id;
    }
}
```

新建 `DocumentController.java`：

```java
package com.agentlab.document;

import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestAttribute;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.multipart.MultipartFile;
import org.springframework.web.server.ResponseStatusException;

import java.util.UUID;

@RestController
@RequestMapping("/api/documents")
public class DocumentController {
    private final DocumentService service;

    public DocumentController(DocumentService service) {
        this.service = service;
    }

    @PostMapping(consumes = MediaType.MULTIPART_FORM_DATA_VALUE)
    public ResponseEntity<DocumentView> upload(
            @RequestParam("file") MultipartFile file,
            @RequestAttribute("username") String username) {
        return ResponseEntity.status(HttpStatus.ACCEPTED).body(service.upload(file, username));
    }

    @GetMapping("/{id}")
    public DocumentView get(@PathVariable String id,
                            @RequestAttribute("username") String username) {
        try {
            return service.get(UUID.fromString(id), username);
        } catch (IllegalArgumentException e) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "invalid document id");
        }
    }
}
```

### S3（30 分钟）把 `/api/chat` 接到 FastAPI

新建 `java-api/src/main/java/com/agentlab/chat/ChatDtos.java`：

```java
package com.agentlab.chat;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;

import java.util.List;

public final class ChatDtos {
    private ChatDtos() {
    }

    public record Message(String role, String text) {
    }

    public record DeepChatRequest(List<Message> messages) {
    }

    public record AskRequest(String question) {
    }

    @JsonIgnoreProperties(ignoreUnknown = true)
    public record Source(
            int n,
            @JsonProperty("doc_id") String docId,
            @JsonProperty("chunk_id") Integer chunkId,
            @JsonProperty("page_start") int pageStart,
            @JsonProperty("page_end") int pageEnd,
            String content,
            Double score
    ) {
    }

    @JsonIgnoreProperties(ignoreUnknown = true)
    public record AiAnswer(String answer, List<Source> sources) {
    }

    public record ChatReply(String text, List<Source> sources) {
    }
}
```

新建 `ChatController.java`：

```java
package com.agentlab.chat;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.client.RestClient;
import org.springframework.web.server.ResponseStatusException;

import java.util.List;

@RestController
@RequestMapping("/api/chat")
public class ChatController {
    private final RestClient ai;

    public ChatController(@Value("${app.ai-base-url}") String aiBaseUrl) {
        this.ai = RestClient.builder().baseUrl(aiBaseUrl).build();
    }

    @PostMapping
    public ChatDtos.ChatReply chat(@RequestBody ChatDtos.DeepChatRequest request) {
        String question = extractQuestion(request);
        if (question.isBlank()) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "empty message");
        }

        ChatDtos.AiAnswer answer;
        try {
            answer = ai.post()
                    .uri("/rag/ask")
                    .body(new ChatDtos.AskRequest(question))
                    .retrieve()
                    .body(ChatDtos.AiAnswer.class);
        } catch (RuntimeException e) {
            throw new ResponseStatusException(HttpStatus.BAD_GATEWAY, "AI service unavailable");
        }
        if (answer == null) {
            throw new ResponseStatusException(HttpStatus.BAD_GATEWAY, "empty AI response");
        }

        List<ChatDtos.Source> sources = answer.sources() == null ? List.of() : answer.sources();
        String text = answer.answer() == null ? "" : answer.answer();
        if (!sources.isEmpty()) {
            StringBuilder withSources = new StringBuilder(text).append("\n\n来源：");
            for (ChatDtos.Source source : sources) {
                withSources.append("\n[").append(source.n()).append("] p.")
                        .append(source.pageStart()).append("–").append(source.pageEnd());
            }
            text = withSources.toString();
        }
        return new ChatDtos.ChatReply(text, sources);
    }

    private String extractQuestion(ChatDtos.DeepChatRequest request) {
        if (request == null || request.messages() == null) {
            return "";
        }
        for (int i = request.messages().size() - 1; i >= 0; i--) {
            ChatDtos.Message message = request.messages().get(i);
            if (message != null && "user".equals(message.role()) && message.text() != null) {
                return message.text().strip();
            }
        }
        return "";
    }
}
```

编译检查：

```bash
cd ~/ai/agent-lab/java-api
export JAVA_HOME="$(brew --prefix openjdk@21)/libexec/openjdk.jdk/Contents/Home"
export PATH="$JAVA_HOME/bin:$PATH"
./mvnw -q -DskipTests package
```

**预期**：exit 0，`target/java-api-0.0.1-SNAPSHOT.jar` 更新成功。

### S4（25 分钟）本地三进程联调：上传 → READY → 问答

开三个终端，都从 `~/ai/agent-lab` 启动：

```bash
# A：Python RAG API
PYTHONPATH=. uv run uvicorn src.api.main:app --port 8000

# B：Python worker（RabbitMQ 必须已启动）
PYTHONPATH=. uv run python -m src.rag.worker

# C：Java（用同一个 uploads 目录）
UPLOAD_DIR="$PWD/uploads" java -jar java-api/target/java-api-0.0.1-SNAPSHOT.jar
```

登录取 token（没有 `demo` 就先用 `/api/auth/register` 注册）：

```bash
TOKEN=$(curl -s -X POST http://localhost:8080/api/auth/login \
  -H 'content-type: application/json' \
  -d '{"username":"demo","password":"demo123"}' \
  | uv run python -c 'import json,sys; print(json.load(sys.stdin)["token"])')
echo "$TOKEN"
```

上传 PDF：

```bash
RESP=$(curl -s -X POST http://localhost:8080/api/documents \
  -H "Authorization: Bearer $TOKEN" \
  -F file=@data/rag/source.pdf)
echo "$RESP"
DOC_ID=$(echo "$RESP" | uv run python -c 'import json,sys; print(json.load(sys.stdin)["id"])')
```

**预期**：返回 202 的 JSON，status 为 `QUEUED`，带 `id`。接着轮询：

```bash
for i in 1 2 3 4 5 6 7 8 9 10; do
  curl -s "http://localhost:8080/api/documents/$DOC_ID" \
    -H "Authorization: Bearer $TOKEN"
  echo
  sleep 3
done
```

**预期**：状态会从 `QUEUED`（或直接 `PROCESSING`）变成 `READY`，`pages` 约 121，`chunkCount` 约 444（你当前 semantic）。如果停在 `FAILED`，用 `error` 字段和 worker 终端日志找原因。

问答：

```bash
curl -s -X POST http://localhost:8080/api/chat \
  -H "Authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' \
  -d '{"messages":[{"role":"user","text":"用你知道 PDF 有答案的问题"}]}' \
  | uv run python -m json.tool
```

**预期**：返回 `{"text":"... [1] ...\n\n来源：\n[1] p.xx–yy", "sources":[...]}`。这已经走完了 **鉴权 → Java → Python → hybrid+rerank → LLM → 引用** 的完整链路；D23 只是把它接到页面。

### S5（15 分钟）提交

```bash
cd ~/ai/agent-lab
git add -A
git commit -m "D21: Java upload, async ingest and chat proxy"
```

## Verify

```bash
curl -s -o /dev/null -w '%{http_code}\n' http://localhost:8080/api/documents
# 预期 401（不带 token）

curl -s -o /dev/null -w '%{http_code}\n' \
  -X POST http://localhost:8080/api/chat -H 'content-type: application/json' \
  -d '{"messages":[{"role":"user","text":"hi"}]}'
# 预期 401
```

## Done

- [ ] 上传只接受 PDF，大小 ≤ 20MB，落盘名字是 `<uuid>.pdf`
- [ ] `documents` 状态能通过 `GET /api/documents/{id}` 查到
- [ ] Java 发到 `rag.ingest` 的消息能被 Python worker 消费并更新为 READY
- [ ] Java `/api/chat` 能从 FastAPI 拿到答案并返回带来源的 `text`
- [ ] 无 token 访问文档/聊天接口返回 401
- [ ] 已从 `agent-lab` 根目录启动 Java，确认 `UPLOAD_DIR` 与 worker 相同
- [ ] 已 commit

## 卡住时

| 现象 | 解决 |
|---|---|
| 上传 202，但一直是 `QUEUED` | worker 没启动 / 没连接成功；看 worker 终端、Rabbit 管理页队列是否有消息；Java 与 worker 都连同一 RabbitMQ |
| 队列里有消息，worker 一消费就 `FAILED` | 看 `documents.error`、worker traceback；最常见是 `uploads/<uuid>.pdf` 在 worker 视角不存在（启动目录/`UPLOAD_DIR` 不一致） |
| worker 连的库和 Java 不一样 | Java 用 `SPRING_DATASOURCE_URL`（本机默认 `localhost:5432`），Python 用 `RAG_DATABASE_URL`；确保指向同一数据库 |
| 上传时 500 "queue publish failed" | RabbitMQ 没开或队列未声明；先确保 D19 的 rabbitmq 容器/队列在线 |
| `/api/chat` 502 | Python API 不在 8000；看 Java 的 `app.ai-base-url`；或者 FastAPI 调 rerank 超时/报错 |
| `/api/chat` 返回字段不是 `text` | Deep Chat 只认 `text`；这里是 `ChatReply(text, sources)`，不要直接把 Python 的 `answer` 字段原样返回 |
| 上传 PDF 后接口只认 .pdf | 确认文件名/`Content-Type`；`curl -F file=@...` 必须用 `file` 这个字段名 |
| 重复上传同一份 PDF | 会新建一个 doc_id，所以检索里会有重复内容；W3 容忍重复，正式去重留 W4 |
| 超过 1 分钟才 READY | 看是否首次在加载 embedding/rerank 模型；继续轮询，同时看 worker 日志 |
