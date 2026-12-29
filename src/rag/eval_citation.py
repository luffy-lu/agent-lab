"""对 20 条可回答题跑完整 RAG，统计引用是否落到 gold page。"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
from pathlib import Path

from src.rag.answer import answer
from src.rag.eval import load_eval

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data" / "rag"


async def evaluate_citations(mode: str = "rerank", strategy: str = "semantic",
                             top_k: int = 5) -> dict:
    rows = [row for row in load_eval() if row.get("answerable", True)]
    details: list[dict] = []
    hits = with_citation = errors = 0
    for row in rows:
        try:
            result = await answer(row["question"], top_k=top_k, mode=mode, strategy=strategy)
        except Exception as exc:
            errors += 1
            details.append({"id": row["id"], "question": row["question"],
                            "gold_pages": row["gold_pages"], "error": str(exc)})
            continue
        text = result["answer"]
        sources = result["sources"]
        cited_pages = sorted({
            page for source in sources
            for page in range(source["page_start"], source["page_end"] + 1)
        })
        citation_present = bool(re.search(r"\[\d+\]", text)) and bool(sources)
        hit = bool(set(cited_pages) & set(row["gold_pages"]))
        hits += int(hit)
        with_citation += int(citation_present)
        details.append({
            "id": row["id"], "question": row["question"],
            "gold_pages": row["gold_pages"], "citation_present": citation_present,
            "cited_pages": cited_pages, "hit": hit, "answer": text,
            "sources": [{"n": s["n"], "page_start": s["page_start"],
                         "page_end": s["page_end"]} for s in sources],
        })
    n = len(rows)
    return {
        "mode": mode, "strategy": strategy, "n": n, "errors": errors,
        "with_citation": with_citation, "cited_gold_hits": hits,
        "citation_page_hit_rate": round(hits / n, 3) if n else 0.0,
        "details": details,
    }


async def run() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", default="rerank")
    parser.add_argument("--strategy", default="semantic")
    parser.add_argument("--top-k", type=int, default=5)
    args = parser.parse_args()
    report = await evaluate_citations(args.mode, args.strategy, args.top_k)
    path = DATA_DIR / f"citation_{args.mode}_{args.strategy}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"mode={args.mode} strategy={args.strategy} "
        f"with_citation={report['with_citation']}/{report['n']} "
        f"cited_page_hit={report['cited_gold_hits']}/{report['n']} "
        f"({report['citation_page_hit_rate']:.3f}) errors={report['errors']}"
    )
    print(f"details -> {path}")


if __name__ == "__main__":
    asyncio.run(run())