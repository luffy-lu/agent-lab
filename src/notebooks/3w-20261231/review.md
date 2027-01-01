# D20 复习：Spring Boot 业务层与鉴权骨架

## 一、为什么 Java 层不是"AI 包一层 Controller"

从 D20 起进入双服务：浏览器带 `Bearer token` 调 Spring Boot，Spring Boot 内部调 FastAPI / 发 MQ。两层分工是**确定性 vs 能力**：

| 层 | 负责 | 不负责 |
| --- | --- | --- |
| Spring Boot（业务层） | 谁在用（鉴权）、谁能传（资源所有权）、任务到哪了（documents 状态）、限流/重试 | 切片、embedding、检索、生成 |
| FastAPI（AI 层，D19） | `/rag/ask` 全链路、异步入库 worker | 用户、权限、任务状态 |

Java 层存在的意义是业务的确定性：AI 层回答"对不对"，业务层回答"能不能问、能不能传、传到哪了"。W3 只做**鉴权 + 上传/异步摄入**，配额计费明确砍掉——克制范围，先把闭环跑通。

## 二、环境与项目：三个 Boot 4 迁移坑

1. **JDK 21**：Spring Boot 4.1.4 要求 Java 21+，本机默认 Zulu 8，不切换则 `invalid target release: 21`。`brew install openjdk@21` + `export JAVA_HOME/PATH`，每次新终端用 `./mvnw -v` 确认；
2. **starter 改名**：`spring-boot-starter-web` → **`spring-boot-starter-webmvc`**，照旧教程手改会 `Could not resolve dependencies`——按 start.spring.io 生成结果为准；
3. **Jackson 3**：包名变 `tools.jackson.*`——今天不直接用 Jackson API，避开迁移面。

生成参数（记住依赖清单）：Boot 4.1.4、Java 21、`web, jdbc, rabbitmq, postgresql, validation`，另加 `spring-security-crypto`。数据访问用 **JdbcTemplate 不用 JPA**——总共几张表，ORM 是多余的重量。

## 三、密码与 token：两套机制各管一件事

| | 密码（BCrypt） | token（HMAC 签名） |
| --- | --- | --- |
| 存哪 | `app_user.password_hash`，**只存哈希** | 不落库，客户端持有 |
| 目的 | 证明"你知道密码"（登录那一刻） | 之后每次请求证明"你是谁"（24h 内） |
| 算法 | `BCryptPasswordEncoder.encode/matches`（带盐、慢哈希） | `HMAC-SHA256(payload, app.jwt-secret)` |
| 关键点 | `matches(明文, 哈希)` 内部验盐 | 只签名**不加密**——payload 可读，不能放敏感信息 |

token 链路：

```text
issue: raw = "username|exp(now+86400)" → base64url → payload + "." + sign(payload)
verify: 按最后 '.' 拆 → 重算签名 + MessageDigest.isEqual（常量时间，不用 ==）
        → 解码 payload 按最后 '|' 拆 exp → 过期返回 empty → 返回 username
纪律:   先验签、再验过期；密钥从 APP_JWT_SECRET 读，默认值仅本地
```

为什么常量时间比较：`==` 遇到不匹配的字节会提前返回，攻击者可按字节逐位猜签名（时序攻击）。

## 四、接口与 Filter（设计）

| 接口/组件 | 行为 | 状态码 |
| --- | --- | --- |
| `POST /api/auth/register` | 重名检查 → BCrypt 落库 → 发 token | 200 / **409** / 400 |
| `POST /api/auth/login` | `matches` 失败统一回"bad username or password" | 200 / **401** / 400 |
| `GET /api/health` | 公开 | 200 |
| `AuthFilter`（设计） | 只拦 `/api/**`；放行 `/api/auth/**`、`/api/health`；`Bearer` 验签后 `setAttribute("username")`，失败写 401 JSON | **401** |

校验链顺序：bean validation（record 上的 `@NotBlank/@Size/@Pattern`）→ `@Valid` 挡在业务前返回 400 → 业务逻辑 → `ResponseStatusException`。登录不区分"用户不存在/密码错"，防用户名枚举。

**仓库状态**：commit `5972e98` 先落地了 TokenService/AuthController/SecurityConfig/HealthController，初稿缺 `AuthFilter`（token 发得出来没人消费），**收尾时已补齐**——Filter 写入后 `/api/**` 的 401 拦截生效，无 token 请求 `/api/not-exist` 返回 401 而非 404。`uploads/` 也已进根 `.gitignore`，测试 PDF 用 `git rm --cached` 取消跟踪（本地保留）。

## 五、配置纪律与启动

```properties
全部 ${ENV:default} 形式：本机用默认，D22 compose 用环境变量覆盖
app.upload-dir=${UPLOAD_DIR:uploads}      ← 必须和 Python worker 看到同一目录
app.ai-base-url=http://localhost:8000     ← 指向 D19 FastAPI
```

启动三件事：`./mvnw -DskipTests package`（默认 contextLoads 连不上库会红，今天不耗在集成测试上）→ **回到仓库根目录** `java -jar`（相对路径 `uploads` 才解析对）→ curl 验证：health 200、register 返回 token、`/api/not-exist` 401（依赖 AuthFilter，收尾补齐后可通过）。

## 六、与前后天的衔接

```text
D19 冻结契约：/rag/ask schema、{document_id} 消息、documents.status
D20 加鉴权：token 格式、错误码、共享 uploads 目录、AI_BASE_URL      ← 今天
D21 补 Filter + 上传/MQ 联调（Java 存文件 → 发消息 → 轮询状态）
D22 compose：环境变量统一覆盖三个地址；D23 前端拿 token 调一切
```

一句话：**BCrypt 管密码、HMAC token 管 24 小时内的身份、Filter 管入口（设计已定、代码待补）、环境变量管配置——Java 层只做确定性的事，AI 能力原样留在 FastAPI；Boot 4 的三个坑（JDK21、webmvc starter、Jackson3）是照旧教程必踩的雷。**
