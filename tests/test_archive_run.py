import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from scripts import archive_run


class ArchiveRunTests(unittest.TestCase):
    def test_build_archive_bundle_preserves_digest_and_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            out_dir = tmp_path / "output"
            out_dir.mkdir()
            sample = {
                "generated_at": "2026-12-03T21:59:16+00:00",
                "timezone": "Asia/Shanghai",
                "lookback_hours": 24,
                "item_count": 2,
                "items": [
                    {"source": "AIHOT", "title": "A", "cn_title": "甲", "cn_summary": "摘要甲", "link": "https://a.example"},
                    {"source": "Hacker News", "title": "B", "cn_title": "乙", "cn_summary": "摘要乙", "link": "https://b.example"},
                ],
            }
            (out_dir / "ai-news.json").write_text(json.dumps(sample, ensure_ascii=False), encoding="utf-8")

            bundle_root = tmp_path / "archive_bundle"
            utc_ts = datetime(2026, 12, 3, 21, 59, 16, tzinfo=timezone.utc)
            run_dir = archive_run.build_archive_bundle(out_dir, bundle_root, now_utc=utc_ts, run_id="47212518492")

            self.assertTrue(run_dir.as_posix().endswith("ai-news-daily/2026-12/2026-12-04/0559_run-47212518492"))
            self.assertTrue((run_dir / "result.json").exists())
            meta = json.loads((run_dir / "run-meta.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["item_count"], 2)
            self.assertEqual(meta["source_counts"], {"AIHOT": 1, "Hacker News": 1})
            self.assertIn("result.json", meta["files_sha256"])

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
