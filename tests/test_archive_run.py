import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from scripts import archive_run


class ArchiveRunTests(unittest.TestCase):
    def test_build_archive_bundle_preserves_digest_and_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            out_dir = tmp_path / "output"
            out_dir.mkdir()
            stg_dir = tmp_path / "staging"
            stg_dir.mkdir()
            (stg_dir / "reddit-stats.json").write_text(
                json.dumps({"r/LocalLLaMA": {"backend": "arctic_shift", "count": 12}}),
                encoding="utf-8",
            )
            sample = {
                "generated_at": "2026-12-03T21:59:16+00:00",
                "timezone": "Asia/Shanghai",
                "lookback_hours": 24,
                "item_count": 2,
                "items": [
                    {"source": "AIHOT", "title": "A", "cn_title": "甲", "cn_summary": "摘要甲", "link": "https://a.example"},
                    {"source": "r/LocalLLaMA", "title": "B", "cn_title": "乙", "cn_summary": "摘要乙", "link": "https://b.example"},
                ],
            }
            (out_dir / "ai-news.json").write_text(json.dumps(sample, ensure_ascii=False), encoding="utf-8")

            bundle_root = tmp_path / "archive_bundle"
            summary_file = tmp_path / "step_summary.md"
            utc_ts = datetime(2026, 12, 3, 23, 28, 16, tzinfo=timezone.utc)
            with patch.dict(
                os.environ,
                {
                    "GITHUB_EVENT_NAME": "schedule",
                    "SCHEDULED_CRON": "13 23 * * *",
                    "GITHUB_STEP_SUMMARY": str(summary_file),
                },
            ):
                run_dir = archive_run.build_archive_bundle(
                    out_dir, bundle_root, now_utc=utc_ts, run_id="47212518492", staging_dir=stg_dir
                )

            self.assertTrue(run_dir.as_posix().endswith("ai-news-daily/2026-12/2026-12-04/0728_run-47212518492"))
            self.assertTrue((run_dir / "result.json").exists())
            meta = json.loads((run_dir / "run-meta.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["item_count"], 2)
            self.assertEqual(meta["schedule_delay_minutes"], 15)
            self.assertEqual(meta["source_counts"], {"AIHOT": 1, "r/LocalLLaMA": 1})
            self.assertEqual(meta["reddit_stats"]["r/LocalLLaMA"]["backend"], "arctic_shift")
            self.assertIn("result.json", meta["files_sha256"])

            summary_md = summary_file.read_text(encoding="utf-8")
            self.assertIn("AI News Daily Run Summary", summary_md)
            self.assertIn("15 min", summary_md)
            self.assertIn("arctic_shift", summary_md)

            delivery_raw = (run_dir / "delivery.json").read_text(encoding="utf-8")
            self.assertNotIn("open.feishu.cn", delivery_raw)
            delivery = json.loads(delivery_raw)
            self.assertTrue(delivery["delivered"])
            self.assertEqual(delivery["item_count_sent"], 2)

    def test_missing_output_raises_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):
                archive_run.build_archive_bundle(Path(tmp) / "empty", Path(tmp) / "bundle", run_id="1")


if __name__ == "__main__":
    unittest.main()
