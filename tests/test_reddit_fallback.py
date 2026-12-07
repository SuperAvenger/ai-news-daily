import unittest
from datetime import datetime, timezone
from unittest.mock import Mock, patch

import requests

from scripts import reddit_fallback as reddit


class RedditFallbackTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 8, 30, 0, 0, tzinfo=timezone.utc)

    @patch.object(reddit, "ARCTIC_SHIFT_DELAY_SECONDS", 0)
    @patch.object(reddit, "_fetch_subreddit_arctic_shift")
    @patch.object(reddit, "_fetch_subreddit_rss")
    @patch.object(reddit, "_fetch_subreddit_json")
    def test_json_failure_uses_arctic_shift_first(self, fetch_json, fetch_rss, fetch_arctic):
        fetch_json.side_effect = requests.HTTPError("403")
        fetch_arctic.return_value = [
            {
                "title": "Arctic Shift AI story",
                "link": "https://www.reddit.com/r/artificial/comments/x/story",
                "canonical_url": "https://www.reddit.com/r/artificial/comments/x/story",
                "source": "r/artificial",
                "published_at": self.now.isoformat(),
                "score": 120,
                "points": 120,
                "comments": 45,
                "summary": "recovered",
                "weight": 0,
            }
        ]

        with patch.object(reddit, "SUBREDDITS", ("artificial",)):
            rows = reddit.fetch_reddit_ai_resilient(8, self.now)

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["title"], "Arctic Shift AI story")
        self.assertEqual(reddit.LAST_REDDIT_STATS["r/artificial"]["backend"], "arctic_shift")
        fetch_arctic.assert_called_once()
        fetch_rss.assert_not_called()

    @patch.object(reddit, "ARCTIC_SHIFT_DELAY_SECONDS", 0)
    @patch.object(reddit, "_fetch_subreddit_google_news")
    @patch.object(reddit, "_fetch_subreddit_rss")
    @patch.object(reddit, "_fetch_subreddit_arctic_shift")
    @patch.object(reddit, "_fetch_subreddit_json")
    def test_json_and_arctic_failure_uses_rss(self, fetch_json, fetch_arctic, fetch_rss, fetch_gnews):
        fetch_json.side_effect = requests.HTTPError("403")
        fetch_arctic.side_effect = requests.HTTPError("503")
        fetch_rss.return_value = [
            {
                "title": "AI fallback story",
                "link": "https://www.reddit.com/r/artificial/comments/x/story",
                "canonical_url": "https://www.reddit.com/r/artificial/comments/x/story",
                "source": "r/artificial",
                "published_at": self.now.isoformat(),
                "score": 0,
                "points": 0,
                "comments": 0,
                "summary": "fallback",
                "weight": 0,
            }
        ]

        with patch.object(reddit, "SUBREDDITS", ("artificial",)):
            rows = reddit.fetch_reddit_ai_resilient(8, self.now)

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["source"], "r/artificial")
        self.assertEqual(reddit.LAST_REDDIT_STATS["r/artificial"]["backend"], "reddit_rss")
        fetch_rss.assert_called_once()
        fetch_gnews.assert_not_called()

    @patch.object(reddit, "ARCTIC_SHIFT_DELAY_SECONDS", 0)
    @patch.object(reddit, "_fetch_subreddit_google_news")
    @patch.object(reddit, "_fetch_subreddit_rss")
    @patch.object(reddit, "_fetch_subreddit_arctic_shift")
    @patch.object(reddit, "_fetch_subreddit_json")
    def test_all_primary_failures_fall_back_to_google_news(
        self, fetch_json, fetch_arctic, fetch_rss, fetch_gnews
    ):
        fetch_json.side_effect = requests.HTTPError("403")
        fetch_arctic.side_effect = requests.HTTPError("500")
        fetch_rss.side_effect = requests.HTTPError("429")
        fetch_gnews.return_value = [
            {
                "title": "Google News Reddit story",
                "link": "https://news.google.com/rss/articles/abc",
                "canonical_url": "https://news.google.com/rss/articles/abc",
                "source": "r/LocalLLaMA",
                "published_at": self.now.isoformat(),
                "score": 0,
                "points": 0,
                "comments": 0,
                "summary": "",
                "weight": 0,
            }
        ]

        with patch.object(reddit, "SUBREDDITS", ("LocalLLaMA",)):
            rows = reddit.fetch_reddit_ai_resilient(8, self.now)

        self.assertEqual(len(rows), 1)
        self.assertEqual(reddit.LAST_REDDIT_STATS["r/LocalLLaMA"]["backend"], "google_news_rss")
        fetch_gnews.assert_called_once()

    @patch.object(reddit, "_fetch_subreddit_arctic_shift")
    @patch.object(reddit, "_fetch_subreddit_rss")
    @patch.object(reddit, "_fetch_subreddit_json")
    def test_json_success_does_not_call_fallbacks(self, fetch_json, fetch_rss, fetch_arctic):
        fetch_json.return_value = []
        with patch.object(reddit, "SUBREDDITS", ("LocalLLaMA",)):
            rows = reddit.fetch_reddit_ai_resilient(8, self.now)
        self.assertEqual(rows, [])
        fetch_arctic.assert_not_called()
        fetch_rss.assert_not_called()

    @patch.object(reddit.requests, "get")
    def test_arctic_shift_parses_recent_and_skips_stickied(self, get):
        response = Mock(status_code=200)
        response.raise_for_status.return_value = None
        response.json.return_value = {
            "data": [
                {
                    "title": "Pinned thread",
                    "stickied": True,
                    "created_utc": int(self.now.timestamp()) - 3600,
                    "url": "https://www.reddit.com/r/LocalLLaMA/comments/pin/x",
                    "score": 999,
                },
                {
                    "title": "Fresh open weights release",
                    "stickied": False,
                    "created_utc": int(self.now.timestamp()) - 3600,
                    "url": "https://example.com/release",
                    "score": 250,
                    "num_comments": 40,
                    "selftext": "Great benchmark improvements",
                },
            ]
        }
        get.return_value = response

        rows = reddit._fetch_subreddit_arctic_shift("LocalLLaMA", self.now)

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["title"], "Fresh open weights release")
        self.assertEqual(rows[0]["score"], 250)
        self.assertEqual(rows[0]["source"], "r/LocalLLaMA")

    @patch.object(reddit.requests, "get")
    def test_rss_parses_recent_atom_entry(self, get):
        response = Mock()
        response.raise_for_status.return_value = None
        response.content = b'''<?xml version="1.0" encoding="UTF-8"?>
        <feed xmlns="http://www.w3.org/2005/Atom">
          <entry>
            <title>AI model update</title>
            <link href="https://www.reddit.com/r/artificial/comments/x/story" />
            <updated>2026-08-29T23:30:00+00:00</updated>
            <content type="html">New AI model discussion</content>
          </entry>
        </feed>'''
        get.return_value = response

        rows = reddit._fetch_subreddit_rss("artificial", self.now)

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["title"], "AI model update")
        self.assertEqual(rows[0]["source"], "r/artificial")


if __name__ == "__main__":
    unittest.main()
