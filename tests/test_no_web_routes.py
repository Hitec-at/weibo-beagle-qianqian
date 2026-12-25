from __future__ import annotations

import unittest

from app.main import app


def route_paths(routes) -> set[str]:
    paths: set[str] = set()
    for route in routes:
        path = getattr(route, "path", None)
        if path is not None:
            paths.add(path)
        included = getattr(route, "original_router", None)
        if included is not None:
            paths.update(route_paths(included.routes))
    return paths


class NoWebRoutesTest(unittest.TestCase):
    def test_web_pages_and_docs_are_not_registered(self) -> None:
        paths = route_paths(app.routes)

        for forbidden in (
            "/",
            "/memes",
            "/fan-memes",
            "/memes/all",
            "/fan-memes/all",
            "/meme/{slug}",
            "/interactions",
            "/interactions/mengqian-cp",
            "/photos",
            "/search",
            "/post/{pid}",
            "/img",
            "/video/{pid}",
            "/static",
            "/docs",
            "/redoc",
            "/openapi.json",
        ):
            with self.subTest(path=forbidden):
                self.assertNotIn(forbidden, paths)

    def test_miniapp_api_and_health_routes_remain(self) -> None:
        paths = route_paths(app.routes)

        for required in (
            "/healthz",
            "/api/v1/healthz",
            "/api/v1/bootstrap",
            "/api/v1/featured",
            "/api/v1/posts",
            "/api/v1/search",
            "/api/v1/posts/{post_id}",
            "/api/v1/posts/{post_id}/video",
            "/api/v1/media/image",
        ):
            with self.subTest(path=required):
                self.assertIn(required, paths)


if __name__ == "__main__":
    unittest.main()
