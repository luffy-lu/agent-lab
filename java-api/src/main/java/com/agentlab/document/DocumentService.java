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