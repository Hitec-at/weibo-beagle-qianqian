from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from starlette.requests import Request

from app.main import fan_meme_index, fan_memes_all, meme_detail


def request_for(path: str, query: bytes = b"") -> Request:
    return Request(
        {
            "type": "http",
            "method": "GET",
            "scheme": "https",
            "server": ("testserver", 443),
            "path": path,
            "query_string": query,
            "headers": [],
        }
    )


class MemeRouteTest(unittest.TestCase):
    def test_fan_meme_index_is_available(self) -> None:
        response = fan_meme_index(request_for("/fan-memes"))

        self.assertEqual(response.status_code, 200)
        self.assertIn("i钱创作", response.body.decode("utf-8"))

    def test_fan_meme_all_is_available(self) -> None:
        response = fan_memes_all(request_for("/fan-memes/all"), page=1)

        self.assertEqual(response.status_code, 200)
        self.assertIn("i钱创作", response.body.decode("utf-8"))

    def test_legacy_fanguoji_url_redirects_to_fanlaji(self) -> None:
        response = meme_detail(
            request_for("/meme/fanguoji", b"page=2&sort=hot"),
            "fanguoji",
            page=2,
        )

        self.assertEqual(response.status_code, 308)
        self.assertEqual(response.headers["location"], "/meme/fanlaji?page=2&sort=hot")

    def test_story_detail_uses_public_name_without_renaming_source_row(self) -> None:
        source = {
            "slug": "cunzhang",
            "name": "村长",
            "kind": "fan_fiction",
            "origin": "",
            "explanation": "",
            "boundary": "",
        }
        repo = SimpleNamespace(
            get_meme=lambda slug: source,
            count_list_posts=lambda **kwargs: 0,
            list_posts=lambda **kwargs: {"items": []},
            time_range=lambda: {"min_ts": None, "max_ts": None},
        )

        with patch("app.main.get_repository", return_value=repo):
            response = meme_detail(
                request_for("/meme/cunzhang"), "cunzhang", page=1
            )

        self.assertEqual(response.status_code, 200)
        body = response.body.decode("utf-8")
        self.assertIn("钱田村故事", body)
        self.assertIn("i钱创作", body)
        self.assertEqual(source["name"], "村长")


if __name__ == "__main__":
    unittest.main()
