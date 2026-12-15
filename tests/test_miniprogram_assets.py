from __future__ import annotations

import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MINI = ROOT / "miniprogram"


class MiniProgramAssetTest(unittest.TestCase):
    def test_all_declared_pages_have_native_files(self) -> None:
        app = json.loads((MINI / "app.json").read_text(encoding="utf-8"))
        for page in app["pages"]:
            for suffix in (".js", ".json", ".wxml", ".wxss"):
                path = MINI / (page + suffix)
                if suffix == ".wxss":
                    continue
                self.assertTrue(path.is_file(), str(path))

    def test_api_client_uses_cloud_container_only(self) -> None:
        source = (MINI / "utils" / "api.js").read_text(encoding="utf-8")

        self.assertIn("callContainer", source)
        self.assertIn("X-WX-SERVICE", source)
        self.assertNotIn("wx.request", source)
        self.assertNotIn("XMLHttpRequest", source)

    def test_local_project_uses_native_components(self) -> None:
        app = json.loads((MINI / "app.json").read_text(encoding="utf-8"))
        project = json.loads(
            (MINI / "project.config.json").read_text(encoding="utf-8")
        )

        self.assertEqual(project["compileType"], "miniprogram")
        self.assertEqual(project["appid"], "wxf464fce1b706063d")
        self.assertNotIn("usingComponents", app)

    def test_cloud_hosting_configuration_is_ready(self) -> None:
        config = (MINI / "config.js").read_text(encoding="utf-8")
        app = (MINI / "app.js").read_text(encoding="utf-8")

        self.assertIn('const CLOUD_ENV = "prod-d9g9ubel05ab9e1da";', config)
        self.assertIn('test: "weibo-api-test"', config)
        self.assertIn('production: "weibo-api"', config)
        self.assertIn('develop: SERVICE_NAMES.test', config)
        self.assertIn('trial: SERVICE_NAMES.test', config)
        self.assertIn('release: SERVICE_NAMES.production', config)
        self.assertIn("config.resolveRuntimeConfig(wx)", app)

    def test_feed_grid_uses_two_equal_columns(self) -> None:
        styles = (MINI / "app.wxss").read_text(encoding="utf-8")
        grid = styles.split(".feed-grid {", 1)[1].split("}", 1)[0]
        card = styles.split(".feed-card {", 1)[1].split("}", 1)[0]

        self.assertIn("display: grid;", grid)
        self.assertIn(
            "grid-template-columns: repeat(2, minmax(0, 1fr));",
            grid,
        )
        self.assertIn("box-sizing: border-box;", card)
        self.assertIn("min-width: 0;", card)
        self.assertNotIn("calc(50% - 7rpx)", card)

    def test_pages_do_not_reference_web_dom(self) -> None:
        forbidden = ("document.", "window.", "localStorage")
        for path in (MINI / "pages").rglob("*.js"):
            source = path.read_text(encoding="utf-8")
            for token in forbidden:
                self.assertNotIn(token, source, f"{path}: {token}")


if __name__ == "__main__":
    unittest.main()
