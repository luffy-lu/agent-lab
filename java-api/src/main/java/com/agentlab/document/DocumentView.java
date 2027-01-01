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