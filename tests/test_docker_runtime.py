from __future__ import annotations

import unittest
from pathlib import Path


DOCKERFILE = Path(__file__).resolve().parents[1] / "Dockerfile"
DATA_DIR = Path(__file__).resolve().parents[1] / "data"
APP_MODULES = {
    "config.py",
    "filters.py",
    "memes.py",
    "store.py",
    "weibo_links.py",
}


class DockerRuntimeDependencyTest(unittest.TestCase):
    def test_app_modules_are_copied_into_image(self) -> None:
        dockerfile = DOCKERFILE.read_text(encoding="utf-8")
        for module in APP_MODULES:
            with self.subTest(module=module):
                self.assertIn(module, dockerfile)

    def test_docker_build_context_contains_data_directory(self) -> None:
        self.assertTrue((DATA_DIR / ".gitkeep").is_file())


if __name__ == "__main__":
    unittest.main()
