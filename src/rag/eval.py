"""读取评测集，计算某个切片策略的 Recall@k。"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

from src.rag.retriever import retrieve

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data" / "rag"
EVAL_PATH = ROOT / "eval" / "rag_eval.jsonl"


def load_eval(path: Path = EVAL_PATH) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def hit_at_k(hits: list[dict], gold_pages: list[int]) -> bool:
    gold = set(gold_pages)
    return any(gold & set(range(h["page_start"], h["page_end"] + 1)) for h in hits)


def evaluate(strategy: str = "fixed", k: int = 5, mode: str = "vector") -> dict:
    rows = load_eval()
    answerable = [row for row in rows if row.get("answerable", True)]
    if not answerable:
        raise ValueError("评测集里没有 answerable=true 的题目")

    details: list[dict] = []
    for row in answerable:
        hits = retrieve(row["question"], top_k=k, strategy=strategy, mode=mode)
        details.append({
            "id": row["id"],
            "question": row["question"],
            "type": row.get("type", "unknown"),
            "gold_pages": row["gold_pages"],
            "hit": hit_at_k(hits, row["gold_pages"]),
            "retrieved": [
                {
                    "chunk_id": h["chunk_id"],
                    "page_start": h["page_start"],
                    "page_end": h["page_end"],
                    "score": round(h["score"], 4),
                }
                for h in hits
            ],
        })

    buckets: dict[str, dict] = defaultdict(lambda: {"hits": 0, "total": 0})
    for d in details:
        buckets[d["type"]]["hits"] += int(d["hit"])
        buckets[d["type"]]["total"] += 1
    by_type = {
        name: {**v, "recall": round(v["hits"] / v["total"], 3)}
        for name, v in buckets.items()
    }
    hits_count = sum(int(d["hit"]) for d in details)
    return {
        "mode": mode,
        "strategy": strategy,
        "k": k,
        "n_answerable": len(answerable),
        "hits": hits_count,
        "recall_at_k": round(hits_count / len(answerable), 3),
        "by_type": by_type,
        "details": details,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--strategy", default="fixed")
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument(
        "--mode", default="vector",
        choices=["vector", "bm25", "hybrid", "rerank"],
    )
    args = parser.parse_args()

    report = evaluate(args.strategy, args.k, args.mode)
    name = (f"eval_{args.strategy}.json" if args.mode == "vector"
            else f"eval_{args.mode}_{args.strategy}.json")
    out = DATA_DIR / name
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"mode={report['mode']} strategy={report['strategy']} "
        f"Recall@{report['k']}={report['recall_at_k']:.3f} "
        f"({report['hits']}/{report['n_answerable']})"
    )
    print("by_type:", json.dumps(report["by_type"], ensure_ascii=False))
    for d in report["details"]:
        if not d["hit"]:
            pages = [f"{h['page_start']}-{h['page_end']}" for h in d["retrieved"]]
            print(f"MISS {d['id']} gold={d['gold_pages']} top{report['k']}={pages} | {d['question']}")
    print(f"report -> {out}")


if __name__ == "__main__":
    main()