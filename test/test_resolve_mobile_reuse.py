import importlib.util
import json
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "reuse", Path(__file__).resolve().parents[1] / "tool/resolve_mobile_reuse.py"
)
reuse = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reuse)


class ReuseTest(unittest.TestCase):
    def resolve(self, recorded, expired=False, missing=False, conclusion="success"):
        now = reuse.datetime.datetime.now(reuse.datetime.timezone.utc).isoformat()
        run = {
            "id": 123,
            "created_at": now,
            "event": "workflow_dispatch",
            "conclusion": conclusion,
        }
        artifacts = [{"name": "mobile-reuse-manifest-123", "expired": expired}]
        if not missing:
            artifacts.append({"name": "mobile-sdk-123", "expired": False})

        def download(args, **kwargs):
            (Path(args[-1]) / "reuse.json").write_text(json.dumps(recorded))

        with patch.object(
            reuse, "pages", side_effect=[iter([run]), iter(artifacts)]
        ), patch.object(reuse.subprocess, "run", side_effect=download):
            return reuse.find_run("neug-ai/neug-dart", self.expected)

    expected = {"core_commit": "core", "dart_sdk_commit": "dart", "version": "0.4.1"}

    def test_exact_match(self):
        self.assertEqual(self.resolve(self.expected), "123")

    def test_each_identity_must_match(self):
        for key in self.expected:
            with self.subTest(key=key):
                self.assertEqual(self.resolve({**self.expected, key: "other"}), "")

    def test_unusable_runs(self):
        for options in (
            {"expired": True},
            {"missing": True},
            {"conclusion": "failure"},
        ):
            with self.subTest(options=options):
                self.assertEqual(self.resolve(self.expected, **options), "")

    def test_pagination(self):
        with patch.object(
            reuse, "api", side_effect=[{"rows": list(range(100))}, {"rows": [100]}]
        ):
            self.assertEqual(
                list(reuse.pages("runs?event=workflow_dispatch", "rows")),
                list(range(101)),
            )

    def test_lookup_failure_falls_back(self):
        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "output"
            with patch.dict(
                reuse.os.environ,
                {
                    "GITHUB_OUTPUT": str(output),
                    "CORE_COMMIT": "core",
                    "DART_COMMIT": "dart",
                    "VERSION": "0.4.1",
                },
            ), patch.object(reuse, "find_run", side_effect=OSError("denied")):
                reuse.main()
            self.assertEqual(output.read_text(), "reuse_run_id=\n")
