# D20 检测题（Spring Boot 业务层与鉴权）

建议先合上笔记作答，再对照答案。

## 1. 双服务架构里 Java 层和 Python 层各负责什么？为什么不能只留 FastAPI？

```text
调用方 --Bearer token--> Spring Boot :8080（业务层）--HTTP / MQ--> FastAPI :8000（AI 层）
```

| 层 | 负责 | 不负责 |
|---|---|---|
| Spring Boot | 鉴权、资源所有权、异步任务状态、重试（**业务的确定性**） | 切片、embedding、检索、生成 |
| FastAPI | `/rag/ask` 全链路、异步入库 worker（**能力**） | 用户、权限、任务状态 |

只留 FastAPI 的问题：AI 层是无状态的能力层，它不知道"谁在用、谁能传、任务到哪了"——把鉴权和任务状态塞进去等于让两个职责互相纠缠；而且上传是 30 秒级长任务，必须有业务层做异步编排（D19 已定：Java 存文件发消息，worker 消费）。

一句话：**业务层管确定性（谁、能不能、到哪了），AI 层管能力（切、检、答）——D20 只补第一层的鉴权骨架。**

## 2. 密码和 token 分别用什么机制？各自解决什么问题？

| | 密码（BCrypt） | token（HMAC 签名） |
|---|---|---|
| 存储 | `app_user.password_hash` 只存哈希（带盐慢哈希） | 不落库，客户端 `Authorization: Bearer` 持有 |
| 作用时刻 | 登录那一刻证明"你知道密码" | 之后 24h 每次请求证明"你是谁" |
| 关键调用 | `encode(明文)` 入库 / `matches(明文, 哈希)` 校验 | `issue(username)` 签发 / `verify(token)` 返回 `Optional<username>` |

token 三个纪律：**只签名不加密**（payload 是 base64url，可读，不能放敏感信息）；**先验签再验过期**；签名比较用 **`MessageDigest.isEqual` 常量时间**，不能用 `==`（时序攻击）。密钥 `APP_JWT_SECRET` 从环境变量读，默认值仅本地。

一句话：**BCrypt 回答"密码对不对"（慢、带盐、存哈希），HMAC token 回答"你是谁"（快、对称密钥、24h 过期）——两者不可互相替代。**

## 3. 注册/登录的校验链顺序和错误码语义是什么？

```text
请求 → bean validation（record 上 @NotBlank/@Size/@Pattern，@Valid 触发）
     → 不合法：400（挡在业务逻辑前）
     → register：SELECT count 重名 → 409 CONFLICT；INSERT BCrypt 哈希 → 发 token
     → login：    SELECT password_hash → 无记录或 matches 失败 → 401（统一文案）
```

- 登录失败统一回 `bad username or password`，**不区分用户不存在/密码错**——防用户名枚举；
- 409 是设计语义不是 bug：重名注册"成功地失败"，换用户名或走登录；
- 参数校验注解写在 `record AuthRequest` 上（`username` 3-32 位且 `[A-Za-z0-9_.-]+`，`password` 6-100 位），非法输入进不了 Controller 方法体。

一句话：**400 挡格式、409 挡重名、401 挡身份——三个码各管一段，校验从外到内逐层收紧。**

## 4. AuthFilter 的设计是什么？当前仓库的实际状态如何？

设计（课程 S4）：继承 `OncePerRequestFilter`——

```text
shouldNotFilter: 非 /api/ 前缀、/api/health、/api/auth/** → 放行
doFilterInternal: 取 Authorization: Bearer <token>
  ├─ verify 通过 → request.setAttribute("username", ...) → 放行给 Controller
  └─ 无/坏/过期 token → 401 + {"error":"unauthorized"}（不进业务逻辑）
```

`setAttribute` 是 Filter 与 Controller 的交接方式：Controller 以后从 attribute 取当前用户，实现"资源所有权"检查（D21 用）。

**实际状态**：commit `5972e98` 先只提交了 `TokenService`、`AuthController`、`SecurityConfig`、`HealthController`——`AuthFilter` 初稿缺失时，token 发得出来没人消费，`curl /api/not-exist` 是 404 而非课程预期的 401。**收尾时已把 `AuthFilter.java` 写入仓库**，链路闭合：无 token 访问 `/api/**` 现在会返回 401 + `{"error":"unauthorized"}`，验签通过的请求携带 `username` attribute 进入 Controller。

一句话：**Filter 是"token → 当前用户"的唯一入口，shouldNotFilter 三条件放行、验签后 attribute 交接；当前仓库缺这个类，鉴权链路是断的。**

## 5. 为什么配置全写成 `${ENV:default}`？启动时有哪三个易错点？

```properties
spring.datasource.url=${SPRING_DATASOURCE_URL:jdbc:postgresql://localhost:5432/postgres}
app.jwt-secret=${APP_JWT_SECRET:dev-only-...}
app.upload-dir=${UPLOAD_DIR:uploads}
app.ai-base-url=${AI_BASE_URL:http://localhost:8000}
```

**为什么**：同一份代码，本机开发用默认值（:8000 FastAPI、:5432 pgvector、:5672 RabbitMQ 都是已有服务），D22 compose 用环境变量统一覆盖——数据库密码等敏感项不硬编码进仓库。

启动三个易错点：

1. **shell 还在 Java 8** → `invalid target release: 21`，重新 `export JAVA_HOME` 并用 `./mvnw -v` 确认；
2. **不在仓库根目录启动** → `app.upload-dir` 是相对路径 `uploads`，解析到错误位置，Python worker 找不到文件——Java 和 worker 必须看到同一个目录；
3. **直接 `./mvnw test`** → 默认 `contextLoads` 连不上库就红；今天用 `-DskipTests package`，集成测试等 D22 compose 起来再跑。

另注意 `uploads/` 还没进根 `.gitignore`（测试 PDF 已被跟踪），`java-api/target/` 已由 `java-api/.gitignore` 覆盖。

一句话：**`${ENV:default}` 让一份配置通吃本机和 compose；Java 21、根目录启动、跳过集成测试是启动三查——配置对了，D21 的上传联调才接得上。**
