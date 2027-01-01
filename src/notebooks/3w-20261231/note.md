# D20 笔记：Spring Boot 业务层——双服务架构与鉴权骨架

## 一句话

Java 业务层从今天起步：Spring Boot 4（JDK 21）生成 `java-api` 项目，用 BCrypt 存密码哈希、自写 HMAC 签名 token（24h 有效）+ 注册/登录接口，形成"浏览器 → FastAPI 之上的业务确定性层"的双服务格局——只做鉴权骨架，配额计费砍掉。

## 双服务架构（今天定下的格局）

```mermaid
flowchart TD
    A["浏览器 / 调用方<br/>Authorization: Bearer &lt;token&gt;"] --> B["Spring Boot :8080（业务层）<br/>鉴权 · 资源所有权 · 异步任务 · 状态"]
    B -->|"内部 HTTP /rag/ask"| C["FastAPI :8000（AI 层）<br/>切片 · embedding · 检索 · 生成"]
    B -->|"MQ {document_id}"| D["rag.ingest 队列<br/>（D19 起的 RabbitMQ）"]
    D --> E["Python worker → PG"]
    B --> F[("PG :5432<br/>app_user / documents / rag_chunks")]
    C --> F
```

```text
调用方 --Bearer token--> Spring Boot（谁在用、谁能传、任务到哪了）
                            │ 内部 HTTP / MQ
                            ▼
                         FastAPI（切片、embedding、检索、生成）
```

Java 层的职责是**业务的确定性**：鉴权、资源所有权、异步任务、重试——不是"给 AI 包一层 Controller"。W3 只做鉴权 + 上传/异步摄入；配额和计费明确砍掉。

## 组件表

| 组件 | 位置 | 要点 |
|---|---|---|
| 项目生成 | start.spring.io | Boot 4.1.4、Java 21、deps: web/jdbc/rabbitmq/postgresql/validation |
| `SecurityConfig` | `config/` | 只注册一个 `@Bean PasswordEncoder = BCryptPasswordEncoder`，**不引入整套 Spring Security** |
| `TokenService` | `auth/` | 签发/校验 HMAC-SHA256 token，TTL 24h，密钥 `app.jwt-secret` |
| `AuthController` | `auth/` | `POST /api/auth/register`（重名 409）、`POST /api/auth/login`（失败 401） |
| `HealthController` | `config/` | `GET /api/health` 公开，返回 `{"status":"ok"}` |
| `AuthFilter` | `auth/` | 拦 `/api/**`，验 token 后把 `username` 放 request attribute（收尾时补齐，见下） |
| 数据访问 | `JdbcTemplate` | 只有几张表，不引入 JPA；密码只存 BCrypt 哈希 |
| 配置 | `application.properties` | 全部 `${ENV:default}` 形式，D22 compose 用环境变量覆盖 |

## 关键代码：token 的签发与校验

```text
格式：base64url(username|exp) + "." + base64url(HMAC-SHA256(payload))
      只签名、不加密 → payload 可被读，不能放敏感信息

issue(): raw = "username|" + (now + 86400) → base64url → payload.sign(payload)

verify():
  1. 按最后一个 '.' 拆成 payload / signature
  2. 重算签名，MessageDigest.isEqual 常量时间比较（不能用 ==）
  3. 解码 payload，按最后一个 '|' 拆出 expiresAt，过期 → empty
  4. 返回 username（Optional）
```

三个必须记住的点：**先验签再验过期**；**`MessageDigest.isEqual` 防时序攻击**；两处 `lastIndexOf` 都是防御性写法——payload/signature 是 base64url（本身不含 `.`），username 被 `@Pattern` 限制不含 `|`，理论上用 `indexOf` 也行，但按"最后一个分隔符"切分在格式演化时更稳。

## 关键代码：注册/登录的校验链

```java
public record AuthRequest(
        @NotBlank @Size(min = 3, max = 32)
        @Pattern(regexp = "[A-Za-z0-9_.-]+") String username,
        @NotBlank @Size(min = 6, max = 100) String password) {}

// register: SELECT count 重名 → 409；INSERT BCrypt 哈希 → 发 token
// login:    SELECT password_hash → 无记录或 matches 失败 → 401（不区分"用户不存在/密码错"）
```

- **bean validation 注解在 record 组件上**，`@Valid` 触发，不合法在进业务逻辑前就被 400 挡住；
- 登录失败统一 401 `bad username or password`——不透露用户名是否存在；
- 密码永远不回显、不落明文：库里只有 `passwordEncoder.encode(password)` 的哈希。

## 错误码语义（前后端契约）

| 场景 | 状态码 | 说明 |
|---|---|---|
| 注册用户名已存在 | 409 CONFLICT | 设计如此，换用户名或走登录 |
| 登录失败 / 无 token / token 非法或过期 | 401 UNAUTHORIZED | Filter 或 login 统一出口 |
| 参数不合法（长度/字符集） | 400 | bean validation 挡在业务前 |
| 健康检查 | 200 | `/api/health` 公开 |

## Spring Boot 4 的三个坑（照旧教程会直接失败）

| 坑 | 现状 | 正确姿势 |
|---|---|---|
| JDK 版本 | 本机默认 Java 8，编译报 `invalid target release: 21` | `brew install openjdk@21` + `export JAVA_HOME/PATH`，`./mvnw -v` 确认 |
| starter 名 | 旧教程 `spring-boot-starter-web` 找不到 | Boot 4 是 **`spring-boot-starter-webmvc`**，按 Initializr 生成结果为准 |
| Jackson | Boot 4 配 Jackson 3，包名 `tools.jackson.*` | 今天不直接用 Jackson API，避开迁移面 |

## 配置纪律（`application.properties`）

```properties
spring.datasource.url=${SPRING_DATASOURCE_URL:jdbc:postgresql://localhost:5432/postgres}
app.jwt-secret=${APP_JWT_SECRET:dev-only-secret-change-me-32chars}
app.upload-dir=${UPLOAD_DIR:uploads}
app.ai-base-url=${AI_BASE_URL:http://localhost:8000}   ← 指向 D19 的 FastAPI
```

- 全部 `环境变量:默认值` 形式：本机开发用默认值，D22 compose 靠环境变量覆盖——**数据库密码不硬编码**；
- `app.upload-dir` 必须和 Python worker 的 `UPLOAD_DIR` 指向同一目录，且**回到仓库根目录启动 Java**（相对路径 `uploads` 才解析对）；
- 三个默认地址对应三件已有服务：`:8000` FastAPI（D19）、`:5432` pgvector（W2）、`:5672` RabbitMQ（D19）。

## 收尾补齐的两处（初稿提交时的缺口）

commit `5972e98 D20: Spring Boot auth and business skeleton`（13 个文件）先落地了 `SecurityConfig`、`TokenService`、`AuthController`、`HealthController`、`application.properties` 和默认 `contextLoads` 测试，当时留下两个缺口，收尾时已补上：

1. **`AuthFilter` 已写入** `java-api/.../auth/AuthFilter.java`——`OncePerRequestFilter`、`shouldNotFilter` 放行非 `/api/`、`/api/health` 与 `/api/auth/**`，验签后 `setAttribute("username")`，失败回 401 JSON。至此 token 链路闭合：`curl /api/not-exist` 无 token 返回 401（此前是 404，因为没有任何组件消费 token）；
2. **`uploads/` 已进根 `.gitignore`**，测试 PDF `0000...0001.pdf` 用 `git rm --cached` 取消跟踪（本地文件保留）——`java-api/target/` 此前已由 `java-api/.gitignore` 覆盖。

另：`JavaApiApplicationTests` 是默认 `contextLoads`，连不上库就会红——今天用 `./mvnw -DskipTests package` 绕开，只写 `TokenService` 单元测试即可，集成测试等 D22 compose 起来再跑。

## 位置与接口

```text
D19 服务化（/rag/ask + rag.ingest + documents.status）← 契约已冻结
        ↓
D20 业务层骨架（今天）：JDK21 + Boot4 + BCrypt + HMAC token + 注册/登录
        ↓ 待补 AuthFilter，token 契约已定
D21 上传 + MQ 联调 → D22 compose 统一编排 → D23 前端收口
```

一句话：**D20 用最小代价搭出业务层——BCrypt 管密码、HMAC token 管身份（签名不加密、常量时间比较、24h 过期）、Filter 管入口（收尾补齐后链路闭合）、环境变量管配置；Java 负责确定性，AI 能力仍全部留在 FastAPI。**
