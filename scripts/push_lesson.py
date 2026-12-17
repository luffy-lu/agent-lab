#!/usr/bin/env python3
"""每晚把「第二天」的课程推送到微信（Server酱 Turbo）。

用法：
    uv run python scripts/push_lesson.py --dry-run     # 只打印，不发送
    uv run python scripts/push_lesson.py --test        # 发一条测试消息
    uv run python scripts/push_lesson.py               # 推送明天的课程
    uv run python scripts/push_lesson.py --date 2026-12-18
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
LESSONS_DIR = ROOT / "docs" / "lessons"
TZ = ZoneInfo("Asia/Shanghai")
WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
MAX_CONTENT_BYTES = 28_000

load_dotenv(ROOT / ".env")


def parse_lessons() -> list[dict]:
    """扫描 docs/lessons/D*.md，解析编号、标题、日期（月/日）。"""
    items: list[dict] = []
    for path in sorted(LESSONS_DIR.glob("D*.md")):
        text = path.read_text(encoding="utf-8")
        lines = text.splitlines()
        head = lines[0] if lines else ""
        title_match = re.match(r"#\s+(D\d+)\s*·\s*(.+)", head)
        date_match = re.search(r"^-\s*日期[：:]\s*(\d{1,2})/(\d{1,2})", text, re.MULTILINE)
        if not title_match or not date_match:
            continue
        items.append(
            {
                "id": title_match.group(1),
                "title": title_match.group(2).strip(),
                "month": int(date_match.group(1)),
                "day": int(date_match.group(2)),
                "path": path,
                "text": text,
            }
        )
    return items


def lesson_for(target: date) -> dict | None:
    for item in parse_lessons():
        if (item["month"], item["day"]) == (target.month, target.day):
            return item
    return None


def truncate_bytes(text: str, limit: int) -> str:
    data = text.encode("utf-8")
    if len(data) <= limit:
        return text
    return data[:limit].decode("utf-8", errors="ignore") + "\n\n…（内容过长已截断）"


def build_batches(lessons: list[dict], limit: int = MAX_CONTENT_BYTES) -> list[list[dict]]:
    """把多节课按字节数切成若干条消息（Server酱正文上限 32KB）。"""
    separator = "\n\n---\n\n"
    batches: list[list[dict]] = []
    current: list[dict] = []
    size = 0
    for item in lessons:
        chunk = item["text"].strip()
        extra = len(separator.encode()) if current else 0
        chunk_size = len(chunk.encode())
        if current and size + extra + chunk_size > limit:
            batches.append(current)
            current = []
            size = 0
            extra = 0
        current.append(item)
        size += extra + chunk_size
    if current:
        batches.append(current)
    return batches


def send_serverchan(sendkey: str, title: str, content: str) -> tuple[bool, str]:
    title = " ".join(title.split())  # title 不能含换行
    resp = httpx.post(
        f"https://sctapi.ftqq.com/{sendkey}.send",
        data={"title": title, "desp": truncate_bytes(content, MAX_CONTENT_BYTES)},
        timeout=30,
    )
    resp.raise_for_status()
    payload = resp.json()
    return payload.get("code") == 0, str(payload.get("message", ""))


def main() -> int:
    parser = argparse.ArgumentParser(description="推送明天的课程到微信")
    parser.add_argument("--date", help="目标日期，格式 YYYY-MM-DD；默认明天")
    parser.add_argument("--test", action="store_true", help="发送一条测试消息")
    parser.add_argument(
        "--catchup",
        action="store_true",
        help="补推今天及之前的全部课程（自动分批）",
    )
    parser.add_argument("--dry-run", action="store_true", help="只打印，不发送")
    args = parser.parse_args()

    if args.test and args.catchup:
        parser.error("--test 和 --catchup 不能同时使用")

    messages: list[tuple[str, str]] = []

    if args.catchup:
        now = datetime.now(TZ)
        today = now.date()
        items = [
            item
            for item in parse_lessons()
            if (item["month"], item["day"]) <= (today.month, today.day)
        ]
        items.sort(key=lambda item: (item["month"], item["day"], item["id"]))
        batches = build_batches(items)
        total = len(batches)
        for index, batch in enumerate(batches, 1):
            first, last = batch[0], batch[-1]
            date_range = f"{first['month']}/{first['day']}–{last['month']}/{last['day']}"
            title = f"补推 {index}/{total} · {first['id']}–{last['id']}（{date_range}）"
            content = "\n\n---\n\n".join(item["text"].strip() for item in batch)
            messages.append((title, content))
    elif args.test:
        title = "agent-lab 推送测试"
        content = "如果你在微信看到这条消息，说明 Server酱 已配置成功。\n\n明天开始，每天 23:00 会推送第二天的课程。"
        messages.append((title, content))
    else:
        if args.date:
            target = date.fromisoformat(args.date)
        else:
            target = (datetime.now(TZ) + timedelta(days=1)).date()

        weekday = WEEKDAYS[target.weekday()]
        date_display = f"{target.month}/{target.day} {weekday}"
        lesson = lesson_for(target)

        if lesson is None:
            title = f"明日暂无排课（{date_display}）"
            content = (
                f"在 `docs/lessons/` 下没有找到 {target.month}/{target.day} 的课程文件。\n\n"
                "如果这是课程空档，忽略即可；否则请生成课程后再推送。"
            )
        else:
            title = f"明日课程 {lesson['id']} · {lesson['title']}"
            content = lesson["text"]
        messages.append((title, content))

    if args.dry_run:
        for title, content in messages:
            print("TITLE:", title)
            print("CONTENT-BYTES:", len(content.encode()))
            print("-" * 60)
            print(content[:800])
        return 0

    sendkey = os.getenv("SERVERCHAN_SENDKEY", "").strip()
    if not sendkey:
        print("缺少环境变量 SERVERCHAN_SENDKEY，请先写入 .env", file=sys.stderr)
        return 2

    for title, content in messages:
        ok, message = send_serverchan(sendkey, title, content)
        if not ok:
            print(f"发送失败：{message}", file=sys.stderr)
            return 1
        print(f"已发送：{title}")
        print(content[:800])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
