#!/usr/bin/env python3
"""Build an append-only monthly archive bundle and GitHub Step Summary for ai-news-daily."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo

REPO_ROOT = Path(__file__).resolve().parent.parent
PROJECT_NAME = "ai-news-daily"
DEFAULT_SCHEDULED_CRON = "13 23 * * *"


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _estimate_schedule_delay_minutes(utc_dt: datetime, cron_expr: str) -> Optional[int]:
    """Compute elapsed minutes since the most recent matching daily UTC cron slot."""
    parts = cron_expr.strip().split()
    if len(parts) != 5:
        return None
    try:
        minute = int(parts[0])
        hour = int(parts[1])
    except ValueError:
        return None
    candidate = utc_dt.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate > utc_dt:
        candidate -= timedelta(days=1)
    return max(0, int((utc_dt - candidate).total_seconds() // 60))


def _load_reddit_stats(staging_dir: Path) -> dict[str, Any]:
    stats_file = staging_dir / "reddit-stats.json"
    if not stats_file.exists():
        return {}
    try:
        data = json.loads(stats_file.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def format_step_summary(run_meta: dict[str, Any], run_dir: Path) -> str:
    source_counts = run_meta.get("source_counts") or {}
    reddit_stats = run_meta.get("reddit_stats") or {}
    reddit_total = sum(v for k, v in source_counts.items() if k.startswith("r/"))
    delay = run_meta.get("schedule_delay_minutes")
    delay_text = f"{delay} min" if isinstance(delay, int) else "N/A"

    lines = [
        "## 🤖 AI News Daily Run Summary",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Trigger | `{run_meta.get('trigger_event', 'local')}` (`{run_meta.get('scheduled_cron')}`) |",
        f"| Executed (Local) | `{run_meta.get('executed_at_local')}` |",
        f"| Schedule Delay | `{delay_text}` |",
        f"| Published Items | **{run_meta.get('item_count', 0)}** |",
        f"| Reddit Selected | **{reddit_total}** |",
        f"| Archive Path | `{run_dir.name}` |",
        "",
        "### Source Breakdown",
        "",
        "| Source | Count |",
        "|---|---:|",
    ]
    for src, cnt in sorted(source_counts.items()):
        lines.append(f"| {src} | {cnt} |")
    if reddit_stats:
        lines.extend(["", "### Reddit Fallback Health", "", "| Subreddit | Backend | Fetched |", "|---|---|---:|"])
        for sub, info in sorted(reddit_stats.items()):
            lines.append(f"| {sub} | `{info.get('backend', 'unknown')}` | {info.get('count', 0)} |")
    if reddit_total == 0:
        lines.extend(["", "> ⚠️ **Warning**: Selected 0 Reddit items in this run. Check Reddit/Arctic Shift logs."])
    return "\n".join(lines) + "\n"


def _write_step_summary(markdown: str) -> None:
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if not summary_path:
        return
    try:
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write(markdown)
    except OSError:
        pass


def build_archive_bundle(
    output_dir: Optional[Path] = None,
    bundle_root: Optional[Path] = None,
    now_utc: Optional[datetime] = None,
    run_id: Optional[str] = None,
    delivered: bool = True,
    staging_dir: Optional[Path] = None,
) -> Path:
    tz_name = os.environ.get("APP_TIMEZONE", "Asia/Shanghai")
    tz = ZoneInfo(tz_name)
    utc_dt = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    local_dt = utc_dt.astimezone(tz)
    scheduled_cron = os.environ.get("SCHEDULED_CRON", "").strip() or DEFAULT_SCHEDULED_CRON

    out_dir = Path(output_dir) if output_dir else Path(os.environ.get("OUTPUT_DIR", "").strip() or (REPO_ROOT / "output"))
    root_dir = Path(bundle_root) if bundle_root else Path(
        os.environ.get("ARCHIVE_BUNDLE_DIR", "").strip() or (REPO_ROOT / "archive_bundle")
    )
    stg_dir = Path(staging_dir) if staging_dir else Path(
        os.environ.get("ARCHIVE_STAGING_DIR", "").strip() or (REPO_ROOT / "archive_staging")
    )

    resolved_run_id = run_id or os.environ.get("GITHUB_RUN_ID", "").strip() or f"local-{int(time.time())}"
    run_dir = (
        root_dir
        / PROJECT_NAME
        / local_dt.strftime("%Y-%m")
        / local_dt.strftime("%Y-%m-%d")
        / f"{local_dt.strftime('%H%M')}_run-{resolved_run_id}"
    )
    run_dir.mkdir(parents=True, exist_ok=True)

    files_sha256: dict[str, str] = {}
    item_count = 0
    source_counts: dict[str, int] = {}
    generated_at = None

    src_result = out_dir / "ai-news.json"
    if not src_result.exists():
        raise FileNotFoundError(f"Expected output file not found: {src_result}")

    dst_result = run_dir / "result.json"
    shutil.copy2(src_result, dst_result)
    files_sha256["result.json"] = _sha256_file(dst_result)

    parsed = json.loads(dst_result.read_text(encoding="utf-8"))
    items = parsed.get("items", []) if isinstance(parsed, dict) else []
    item_count = len(items) if isinstance(items, list) else 0
    generated_at = parsed.get("generated_at") if isinstance(parsed, dict) else None
    source_counts = dict(sorted(Counter(str(i.get("source", "unknown")) for i in items if isinstance(i, dict)).items()))
    reddit_stats = _load_reddit_stats(stg_dir)

    delivery_payload = {
        "schema_version": "1.0",
        "channel": "feishu",
        "attempted": True,
        "delivered": bool(delivered),
        "item_count_sent": item_count,
        "error_summary": None,
    }
    dst_delivery = run_dir / "delivery.json"
    dst_delivery.write_text(json.dumps(delivery_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    files_sha256["delivery.json"] = _sha256_file(dst_delivery)

    trigger_event = os.environ.get("GITHUB_EVENT_NAME", "local")
    delay_minutes = (
        _estimate_schedule_delay_minutes(utc_dt, scheduled_cron)
        if trigger_event == "schedule"
        else None
    )

    run_meta: dict[str, Any] = {
        "schema_version": "1.0",
        "project": PROJECT_NAME,
        "run_id": str(resolved_run_id),
        "trigger_event": trigger_event,
        "git_sha": os.environ.get("GITHUB_SHA", "local"),
        "scheduled_cron": scheduled_cron,
        "schedule_delay_minutes": delay_minutes,
        "timezone": tz_name,
        "executed_at_utc": utc_dt.isoformat().replace("+00:00", "Z"),
        "executed_at_local": local_dt.isoformat(),
        "digest_generated_at": generated_at,
        "item_count": item_count,
        "source_counts": source_counts,
        "reddit_stats": reddit_stats,
        "files_sha256": files_sha256,
    }
    (run_dir / "run-meta.json").write_text(
        json.dumps(run_meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    _write_step_summary(format_step_summary(run_meta, run_dir))
    return run_dir


def main() -> None:
    run_dir = build_archive_bundle()
    print(f"Archive bundle written to: {run_dir}")


if __name__ == "__main__":
    main()
