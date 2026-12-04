#!/usr/bin/env python3
"""Build an append-only monthly archive bundle for ai-news-daily runs."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

REPO_ROOT = Path(__file__).resolve().parent.parent
PROJECT_NAME = "ai-news-daily"
SCHEDULED_CRON = "0 23 * * *"


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_archive_bundle(
    output_dir: Optional[Path] = None,
    bundle_root: Optional[Path] = None,
    now_utc: Optional[datetime] = None,
    run_id: Optional[str] = None,
    delivered: bool = True,
) -> Path:
    tz_name = os.environ.get("APP_TIMEZONE", "Asia/Shanghai")
    tz = ZoneInfo(tz_name)
    utc_dt = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    local_dt = utc_dt.astimezone(tz)

    out_dir = Path(output_dir) if output_dir else Path(os.environ.get("OUTPUT_DIR", "").strip() or (REPO_ROOT / "output"))
    root_dir = Path(bundle_root) if bundle_root else Path(
        os.environ.get("ARCHIVE_BUNDLE_DIR", "").strip() or (REPO_ROOT / "archive_bundle")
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

    run_meta = {
        "schema_version": "1.0",
        "project": PROJECT_NAME,
        "run_id": str(resolved_run_id),
        "trigger_event": os.environ.get("GITHUB_EVENT_NAME", "local"),
        "git_sha": os.environ.get("GITHUB_SHA", "local"),
        "scheduled_cron": SCHEDULED_CRON,
        "timezone": tz_name,
        "executed_at_utc": utc_dt.isoformat().replace("+00:00", "Z"),
        "executed_at_local": local_dt.isoformat(),
        "digest_generated_at": generated_at,
        "item_count": item_count,
        "source_counts": source_counts,
        "files_sha256": files_sha256,
    }
    (run_dir / "run-meta.json").write_text(
        json.dumps(run_meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return run_dir


def main() -> None:
    run_dir = build_archive_bundle()
    print(f"Archive bundle written to: {run_dir}")


if __name__ == "__main__":
    main()
