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