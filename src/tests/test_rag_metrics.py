from src.rag.chunk import fixed_chunks
from src.rag.eval import hit_at_k, load_eval


def test_fixed_chunks_overlap_and_pages():
    pages = [
        {"page": 1, "text": "甲" * 300},
        {"page": 2, "text": "乙" * 300},
    ]
    chunks = fixed_chunks(pages, size=400, overlap=80)
    assert len(chunks) >= 2
    assert any(c.page_start == 1 and c.page_end == 2 for c in chunks)
    assert chunks[-1].page_end == 2
    assert chunks[0].content[-80:] == chunks[1].content[:80]


def test_hit_at_k():
    hits = [{"page_start": 10, "page_end": 12}]
    assert hit_at_k(hits, [11])
    assert not hit_at_k(hits, [9])


def test_eval_set_shape():
    rows = load_eval()
    assert 20 <= len(rows) <= 30
    answerable = [row for row in rows if row.get("answerable", True)]
    assert len(answerable) >= 20
    assert all(row["gold_pages"] for row in answerable)