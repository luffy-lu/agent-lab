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