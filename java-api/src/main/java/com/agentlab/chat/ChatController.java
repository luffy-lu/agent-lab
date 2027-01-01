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