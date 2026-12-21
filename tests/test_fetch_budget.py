from __future__ import annotations

import unittest
from unittest.mock import ANY, patch

import fetch_weibo
from fetch_weibo import RateLimiter, StageBudgetExhausted


class StageBudgetTest(unittest.TestCase):
    def test_stops_before_exceeding_run_budget(self) -> None:
        with (
            patch("fetch_weibo.store.reserve_weibo_request", return_value=1) as reserve,
            patch("fetch_weibo.time.sleep"),
        ):
            limiter = RateLimiter(max_requests=1)
            limiter.wait("https://weibo.com/ajax/statuses/mymblog")
            with self.assertRaises(StageBudgetExhausted):
                limiter.wait("https://weibo.com/ajax/statuses/mymblog")

        reserve.assert_called_once()

    def test_rejects_non_positive_run_budget(self) -> None:
        with self.assertRaises(ValueError):
            RateLimiter(max_requests=0)

    def test_uses_doubled_shared_daily_limit(self) -> None:
        with (
            patch(
                "fetch_weibo.store.reserve_weibo_request",
                return_value=1,
            ) as reserve,
            patch("fetch_weibo.config.DAILY_MAX_REQUESTS", 1000),
            patch("fetch_weibo.time.sleep"),
        ):
            RateLimiter().wait(fetch_weibo.MYBLOG_API)

        reserve.assert_called_once_with(
            ANY,
            "timeline",
            "/ajax/statuses/mymblog",
            1000,
        )


if __name__ == "__main__":
    unittest.main()
