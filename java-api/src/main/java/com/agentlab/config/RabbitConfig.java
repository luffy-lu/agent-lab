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