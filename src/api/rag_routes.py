"""暴露给 Java 业务层的内部 RAG 接口。"""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field

from src.rag.answer import answer

router = APIRouter(prefix="/rag", tags=["rag"])


class RagQuestion(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)


class RagSource(BaseModel):
    n: int
    doc_id: str | None = None
    chunk_id: int | None = None
    page_start: int
    page_end: int
    content: str
    score: float | None = None


class RagAnswer(BaseModel):
    answer: str
    sources: list[RagSource]


@router.post("/ask", response_model=RagAnswer)
async def rag_ask(req: RagQuestion) -> RagAnswer:
    result = await answer(req.question, top_k=5)
    return RagAnswer(answer=result["answer"], sources=result["sources"])