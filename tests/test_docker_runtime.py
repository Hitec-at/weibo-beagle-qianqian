from __future__ import annotations

import fnmatch
import unittest
from pathlib import Path, PurePosixPath


DOCKERFILE = Path(__file__).resolve().parents[1] / "Dockerfile"
DOCKERIGNORE = Path(__file__).resolve().parents[1] / ".dockerignore"
DATA_DIR = Path(__file__).resolve().parents[1] / "data"
APP_MODULES = {
    "config.py",
    "filters.py",
    "memes.py",
    "store.py",
    "weibo_links.py",
}
SENSITIVE_PATHS = {
    ".env",
    ".env.local",
    "cloudrun.private",
    "site.private.toml",
    "miniprogram/project.private.config.json",
    ".public-snapshot-denylist.txt",
    "config/cookie.cookie",
}


def dockerignore_matches(pattern: str, path: str) -> bool:
    """Match the globstar patterns used by the cloud hosting CLI."""
    if pattern.startswith("**/"):
        return fnmatch.fnmatchcase(PurePosixPath(path).name, pattern[3:])
    return fnmatch.fnmatchcase(path, pattern)


class DockerRuntimeDependencyTest(unittest.TestCase):
    def test_app_modules_are_copied_into_image(self) -> None:
        dockerfile = DOCKERFILE.read_text(encoding="utf-8")
        for module in APP_MODULES:
            with self.subTest(module=module):
                self.assertIn(module, dockerfile)

    def test_docker_build_context_contains_data_directory(self) -> None:
        self.assertTrue((DATA_DIR / ".gitkeep").is_file())

    def test_private_files_are_excluded_from_docker_build_context(self) -> None:
        patterns = self._dockerignore_patterns()

        for path in sorted(SENSITIVE_PATHS):
            with self.subTest(path=path):
                self.assertTrue(
                    any(dockerignore_matches(pattern, path) for pattern in patterns),
                    f"{path} was not excluded by .dockerignore",
                )

        self.assertFalse(
            any(dockerignore_matches(pattern, "app/main.py") for pattern in patterns)
        )

    def test_database_files_are_excluded_from_docker_build_context(self) -> None:
        patterns = self._dockerignore_patterns()
        for path in (
            "data/weibo.db",
            "data/weibo.db-wal",
            "data/weibo.db-shm",
            "data/weibo.sqlite",
        ):
            with self.subTest(path=path):
                self.assertTrue(
                    any(dockerignore_matches(pattern, path) for pattern in patterns),
                    f"{path} was not excluded by .dockerignore",
                )
        self.assertFalse(
            any(dockerignore_matches(pattern, "data/.gitkeep") for pattern in patterns)
        )

    @staticmethod
    def _dockerignore_patterns() -> tuple[str, ...]:
        return tuple(
            line.strip()
            for line in DOCKERIGNORE.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        )


if __name__ == "__main__":
    unittest.main()
