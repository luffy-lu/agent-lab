"""RabbitMQ 消费者：接收 document_id，处理 PDF 并回写 documents 状态。"""

from __future__ import annotations

import json
import os

import pika
import psycopg

from src.rag.ingest_document import ingest_document
from src.rag.store import DB_URL

QUEUE = "rag.ingest"
RABBITMQ_URL = os.getenv("RABBITMQ_URL", "amqp://guest:guest@localhost:5672/%2F")


def set_status(document_id: str, status: str, *, pages: int | None = None,
               chunk_count: int | None = None, error: str | None = None) -> None:
    with psycopg.connect(DB_URL, autocommit=True) as conn:
        conn.execute(
            """
            UPDATE documents
            SET status = %s, pages = COALESCE(%s, pages),
                chunk_count = COALESCE(%s, chunk_count), error = %s,
                updated_at = now()
            WHERE id = %s::uuid
            """,
            (status, pages, chunk_count, error, document_id),
        )


def on_message(channel, method, properties, body) -> None:
    document_id = None
    try:
        document_id = json.loads(body)["document_id"]
        set_status(document_id, "PROCESSING")
        result = ingest_document(document_id)
        set_status(document_id, "READY", pages=result["pages"],
                   chunk_count=result["chunks"], error=None)
        print(f"READY {document_id}: {result}", flush=True)
    except Exception as exc:
        print(f"FAILED {document_id}: {exc}", flush=True)
        if document_id:
            set_status(document_id, "FAILED", error=str(exc)[:500])
    finally:
        channel.basic_ack(delivery_tag=method.delivery_tag)


def main() -> None:
    connection = pika.BlockingConnection(pika.URLParameters(RABBITMQ_URL))
    channel = connection.channel()
    channel.queue_declare(queue=QUEUE, durable=True)
    channel.basic_qos(prefetch_count=1)
    channel.basic_consume(queue=QUEUE, on_message_callback=on_message)
    print("waiting for rag.ingest messages...", flush=True)
    channel.start_consuming()


if __name__ == "__main__":
    main()