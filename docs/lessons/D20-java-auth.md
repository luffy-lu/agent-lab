# D20 · Java 业务层 1/2：Spring Boot、数据库、鉴权（W3 周四，2h）

- 日期：12/31 周四
- 用时：2h
- 改动：`java-api/pom.xml`、`java-api/src/main/java/com/agentlab/**`、`java-api/src/main/resources/application.properties`
- 前置：D19 完成；`sql/w3_schema.sql` 已应用到本机 5432 的 pgvector 数据库

## Why（只读）

从今天起进入**双服务**：

```
浏览器 / 调用方
      │  Bearer token
      ▼
Spring Boot（业务层：谁在用、谁能传、任务到哪了）
      │  内部 HTTP / MQ
      ▼
FastAPI（AI 层：切片、embedding、检索、生成）
```

Java 层不是"给 AI 包一层 Controller"，而是负责业务的确定性：鉴权、资源所有权、限流、异步任务、重试。W3 只做 **鉴权 + 上传/异步摄入**；配额和计费明确砍掉，把时间留给闭环。

**鉴权选型要克制**：今天只用 `spring-security-crypto` 的 BCrypt 做密码哈希，自己写一个 24 小时有效的 HMAC 签名 token + Servlet Filter；不引入整套 Spring Security OAuth2/Resource Server 配置。它是可用的本地实现，但不是生产级认证方案。

## What（只读）

1. **Spring Boot 4.1.4** 需要 Java 21+；这台机器默认还是 Java 8，先装并切换 JDK 21。
2. **Spring Boot 4 的 starter 变了**：WebMVC 用 `spring-boot-starter-webmvc`，不再是旧教程里的 `spring-boot-starter-web`；Jackson 3 的包是 `tools.jackson.*`。今天不直接用 Jackson API，避免踩这个迁移坑。
3. **JdbcTemplate 足够**：只做几张表，不引入 JPA。用户名唯一；密码只存 BCrypt 哈希。
4. **token 不是密码**：格式 `base64url(username|exp).base64url(HMAC-SHA256)`；只签名不加密，所以不要放敏感信息；密钥从 `APP_JWT_SECRET` 读，默认值仅用于本地。
5. **Filter 只拦 `/api/**`**：`/api/auth/**`、`/api/health` 和静态资源放行；通过后把 `username` 放到 request attribute。
6. **错误码语义**：注册重名 409、登录失败 401、无 token 401、参数不合法 400。

## 通勤读（不占晚上 2h）

| 时段 | 读什么 | 读到能回答 |
|---|---|---|
| 上午 | [Hello-Agents 第 8 章](https://datawhalechina.github.io/hello-agents/#/chapter8/第八章%20记忆与检索) 的 8.4.1–8.4.2 | 文档问答助手通常拆成哪几层？哪些状态必须由业务层保存？ |
| 下午 | [Spring 官方：Building a RESTful Web Service](https://spring.io/guides/gs/rest-service)、[Accessing Relational Data with JDBC](https://spring.io/guides/gs/relational-data-access)（只看结构） | Controller/Service/Repository 各干什么？为什么用 `JdbcTemplate` 也能做事？ |

## How

### S1（15 分钟）切换到 JDK 21

这台机器 `java -version` 还是 Zulu 8；Spring Boot 4 用 Java 8 编译会直接失败。

```bash
brew install openjdk@21
export JAVA_HOME="$(brew --prefix openjdk@21)/libexec/openjdk.jdk/Contents/Home"
export PATH="$JAVA_HOME/bin:$PATH"
java -version
```

**预期**：`openjdk version "21..."`。想让新终端也生效，把这行 `JAVA_HOME=...` 和 `PATH=...` 加到 `~/.zshrc`；D21–D23 每次开新终端都要确认版本。

### S2（25 分钟）生成 Java 项目，加配置

```bash
cd ~/ai/agent-lab
curl -sS -o /tmp/java-api.zip 'https://start.spring.io/starter.zip?type=maven-project&language=java&bootVersion=4.1.4&baseDir=java-api&groupId=com.agentlab&artifactId=java-api&name=java-api&packageName=com.agentlab&javaVersion=21&dependencies=web,jdbc,rabbitmq,postgresql,validation'
unzip -q -o /tmp/java-api.zip -d .
ls java-api
```

生成结果里应该能看到 `pom.xml`、`mvnw`、`src/main/java/com/agentlab/JavaApiApplication.java`。如果 Initializr 的版本已经更新，以生成为准；本课以 4.1.4 验证。

在 `java-api/pom.xml` 的 `<dependencies>` 里加：

```xml
<dependency>
    <groupId>org.springframework.security</groupId>
    <artifactId>spring-security-crypto</artifactId>
</dependency>
```

把 `java-api/src/main/resources/application.properties` 改成：

```properties
server.port=${SERVER_PORT:8080}

spring.datasource.url=${SPRING_DATASOURCE_URL:jdbc:postgresql://localhost:5432/postgres}
spring.datasource.username=${SPRING_DATASOURCE_USERNAME:postgres}
spring.datasource.password=${SPRING_DATASOURCE_PASSWORD:postgres}

spring.rabbitmq.host=${RABBITMQ_HOST:localhost}
spring.rabbitmq.port=${RABBITMQ_PORT:5672}
spring.rabbitmq.username=${RABBITMQ_USERNAME:guest}
spring.rabbitmq.password=${RABBITMQ_PASSWORD:guest}

spring.servlet.multipart.max-file-size=20MB
spring.servlet.multipart.max-request-size=21MB

app.jwt-secret=${APP_JWT_SECRET:dev-only-secret-change-me-32chars}
app.upload-dir=${UPLOAD_DIR:uploads}
app.ai-base-url=${AI_BASE_URL:http://localhost:8000}
```

> 本机开发时 `localhost:8000` 是 D19 的 FastAPI，`localhost:5432` 是已有 pgvector，RabbitMQ 是 D19 起的本地容器；D22 的 compose 会通过环境变量覆盖这些地址。

### S3（30 分钟）BCrypt + HMAC token

新建 `src/main/java/com/agentlab/config/SecurityConfig.java`：

```java
package com.agentlab.config;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.security.crypto.password.PasswordEncoder;

@Configuration
public class SecurityConfig {
    @Bean
    public PasswordEncoder passwordEncoder() {
        return new BCryptPasswordEncoder();
    }
}
```

新建 `src/main/java/com/agentlab/auth/TokenService.java`：

```java
package com.agentlab.auth;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.Instant;
import java.util.Base64;
import java.util.Optional;

@Service
public class TokenService {
    private static final long TTL_SECONDS = 24 * 60 * 60;
    private final byte[] secret;

    public TokenService(@Value("${app.jwt-secret}") String secret) {
        this.secret = secret.getBytes(StandardCharsets.UTF_8);
    }

    public String issue(String username) {
        String raw = username + "|" + (Instant.now().getEpochSecond() + TTL_SECONDS);
        String payload = Base64.getUrlEncoder().withoutPadding()
                .encodeToString(raw.getBytes(StandardCharsets.UTF_8));
        return payload + "." + sign(payload);
    }

    public Optional<String> verify(String token) {
        if (token == null) {
            return Optional.empty();
        }
        int dot = token.lastIndexOf('.');
        if (dot <= 0 || dot == token.length() - 1) {
            return Optional.empty();
        }
        String payload = token.substring(0, dot);
        String signature = token.substring(dot + 1);
        byte[] expected = sign(payload).getBytes(StandardCharsets.UTF_8);
        if (!MessageDigest.isEqual(expected, signature.getBytes(StandardCharsets.UTF_8))) {
            return Optional.empty();
        }
        try {
            String raw = new String(Base64.getUrlDecoder().decode(payload), StandardCharsets.UTF_8);
            int sep = raw.lastIndexOf('|');
            if (sep < 1) {
                return Optional.empty();
            }
            long expiresAt = Long.parseLong(raw.substring(sep + 1));
            if (expiresAt < Instant.now().getEpochSecond()) {
                return Optional.empty();
            }
            return Optional.of(raw.substring(0, sep));
        } catch (IllegalArgumentException e) {
            return Optional.empty();
        }
    }

    private String sign(String payload) {
        try {
            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(secret, "HmacSHA256"));
            return Base64.getUrlEncoder().withoutPadding()
                    .encodeToString(mac.doFinal(payload.getBytes(StandardCharsets.UTF_8)));
        } catch (Exception e) {
            throw new IllegalStateException("cannot sign token", e);
        }
    }
}
```

理解这三件事：`issue()` 给 `exp`；`verify()` 先验签再验过期；`MessageDigest.isEqual` 是常量时间比较，不要写 `==`。

### S4（35 分钟）注册/登录接口 + 鉴权 Filter

新建 `src/main/java/com/agentlab/auth/AuthController.java`：

```java
package com.agentlab.auth;

import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.server.ResponseStatusException;

import java.util.List;

@RestController
@RequestMapping("/api/auth")
public class AuthController {
    private final JdbcTemplate jdbc;
    private final PasswordEncoder passwordEncoder;
    private final TokenService tokens;

    public AuthController(JdbcTemplate jdbc, PasswordEncoder passwordEncoder, TokenService tokens) {
        this.jdbc = jdbc;
        this.passwordEncoder = passwordEncoder;
        this.tokens = tokens;
    }

    public record AuthRequest(
            @NotBlank @Size(min = 3, max = 32)
            @Pattern(regexp = "[A-Za-z0-9_.-]+")
            String username,
            @NotBlank @Size(min = 6, max = 100) String password
    ) {
    }

    public record AuthResponse(String token) {
    }

    @PostMapping("/register")
    public AuthResponse register(@Valid @RequestBody AuthRequest req) {
        Long count = jdbc.queryForObject(
                "SELECT count(*) FROM app_user WHERE username = ?", Long.class, req.username());
        if (count != null && count > 0) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "username already exists");
        }
        jdbc.update(
                "INSERT INTO app_user (username, password_hash) VALUES (?, ?)",
                req.username(), passwordEncoder.encode(req.password()));
        return new AuthResponse(tokens.issue(req.username()));
    }

    @PostMapping("/login")
    public AuthResponse login(@Valid @RequestBody AuthRequest req) {
        List<String> hashes = jdbc.query(
                "SELECT password_hash FROM app_user WHERE username = ?",
                (rs, rowNum) -> rs.getString(1), req.username());
        if (hashes.isEmpty() || !passwordEncoder.matches(req.password(), hashes.get(0))) {
            throw new ResponseStatusException(HttpStatus.UNAUTHORIZED, "bad username or password");
        }
        return new AuthResponse(tokens.issue(req.username()));
    }
}
```

新建 `src/main/java/com/agentlab/auth/AuthFilter.java`：

```java
package com.agentlab.auth;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.http.HttpHeaders;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

import java.io.IOException;
import java.util.Optional;

@Component
public class AuthFilter extends OncePerRequestFilter {
    private final TokenService tokens;

    public AuthFilter(TokenService tokens) {
        this.tokens = tokens;
    }

    @Override
    protected boolean shouldNotFilter(HttpServletRequest request) {
        String path = request.getRequestURI();
        return !path.startsWith("/api/")
                || path.equals("/api/health")
                || path.startsWith("/api/auth/");
    }

    @Override
    protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response,
                                    FilterChain filterChain) throws ServletException, IOException {
        String header = request.getHeader(HttpHeaders.AUTHORIZATION);
        if (header != null && header.startsWith("Bearer ")) {
            Optional<String> username = tokens.verify(header.substring("Bearer ".length()));
            if (username.isPresent()) {
                request.setAttribute("username", username.get());
                filterChain.doFilter(request, response);
                return;
            }
        }
        response.setStatus(HttpServletResponse.SC_UNAUTHORIZED);
        response.setContentType("application/json;charset=UTF-8");
        response.getWriter().write("{\"error\":\"unauthorized\"}");
    }
}
```

新建一个小的 `src/main/java/com/agentlab/config/HealthController.java`：

```java
package com.agentlab.config;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;
import java.util.Map;

@RestController
public class HealthController {
    @GetMapping("/api/health")
    public Map<String, String> health() {
        return Map.of("status", "ok");
    }
}
```

### S5（15 分钟）编译、启动、 curl 鉴权

```bash
cd ~/ai/agent-lab/java-api
export JAVA_HOME="$(brew --prefix openjdk@21)/libexec/openjdk.jdk/Contents/Home"
export PATH="$JAVA_HOME/bin:$PATH"
./mvnw -q -DskipTests package
cd ~/ai/agent-lab
UPLOAD_DIR="$PWD/uploads" java -jar java-api/target/java-api-0.0.1-SNAPSHOT.jar
```

> 一定要回到 `agent-lab` 根目录启动 Java：`app.upload-dir` 默认是相对路径 `uploads`，要和 Python worker 看到的是同一个目录。

另开终端：

```bash
curl -s http://localhost:8080/api/health
# {"status":"ok"}

curl -s -X POST http://localhost:8080/api/auth/register \
  -H 'content-type: application/json' \
  -d '{"username":"demo","password":"demo123"}'
# {"token":"..."}；把 token 存到 TOKEN

curl -i http://localhost:8080/api/health
# 200，health 是公开的
curl -i http://localhost:8080/api/not-exist
# 401（/api/** 默认要 token；这正好验证了 Filter）
```

> `java-api/target/` 和 `uploads/` 要加入 `.gitignore`。如果运行 `./mvnw test` 且上下文测试报连不上数据库，别在这上面耗：今天用 `-DskipTests package`，写一个只测 `TokenService` 的单元测试即可；集成测试等 D22 的 compose 起来后再跑。

提交：

```bash
git add -A
git commit -m "D20: Spring Boot auth and business skeleton"
```

## Verify

```bash
cd ~/ai/agent-lab/java-api
./mvnw -q -DskipTests package
grep -n "spring-security-crypto" pom.xml
curl -s -X POST http://localhost:8080/api/auth/register -H 'content-type: application/json' -d '{"username":"demo2","password":"demo123"}'
```

## Done

- [ ] JDK 21 生效（`java -version` 显示 21）
- [ ] Spring Boot 项目生成，`./mvnw -DskipTests package` 成功
- [ ] `application.properties` 用环境变量，不硬编码数据库密码
- [ ] BCrypt 哈希 + HMAC token 能用（注册再登录都返回 token）
- [ ] `/api/health` 公开；其他 `/api/**` 无 token 返回 401
- [ ] target/uploads 已加入 .gitignore
- [ ] 已 commit

## 卡住时

| 现象 | 解决 |
|---|---|
| `invalid target release: 21` / `class file version` | 当前 shell 还在 Java 8；重新 `export JAVA_HOME=...` 并用 `./mvnw -v` 确认 Java version |
| `Could not resolve dependencies` | Maven 要连中央仓库；检查网络。用 `./mvnw` 而不是系统 Maven 3.5 |
| `Web server failed to start. Port 8080 was already in use` | `lsof -i :8080` 找旧进程；或临时 `SERVER_PORT=8081` |
| 注册返回 500，日志说表不存在 | D19 的 `sql/w3_schema.sql` 没有应用到 Java 连接的库；用 `docker exec pgvector psql -U postgres -c "\dt"` 确认 |
| 启动时报 RabbitMQ 连接失败 | D19 的 rabbitmq 容器没启动；`docker start rabbitmq`；或暂时用 `--spring.rabbitmq.listener.simple.auto-startup=false`（不必今天调） |
| `spring-boot-starter-web` 找不到 | Spring Boot 4 用 `spring-boot-starter-webmvc`；按 S2 重新生成项目，不要照旧教程手改 |
| token 每次都 401 | 检查 `Authorization: Bearer <token>` 的空格；token 是否过期；`APP_JWT_SECRET` 是否重启后变了 |
| 注册两次用户名存在 | 设计如此，返回 409；换用户名，或用登录接口 |
| 想把密码直接存明文 | 不要；这里只存 `passwordEncoder.encode(password)` |
