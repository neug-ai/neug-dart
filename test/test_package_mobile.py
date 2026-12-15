"""Check mobile release contents, including ARM64 device vs simulator swaps."""

import json
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tool import package_mobile as mobile


class MobilePackageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.native = self.root / "native"
        self.version = "1.2.3"
        self.archive = self.root / f"neug-dart-sdk-{self.version}-mobile.tar.gz"
        # Keep the test independent of unrelated changes in the developer checkout.
        sdk = self.root / "dart-sdk"
        sdk.mkdir()
        for path in (
            "README.md",
            "LICENSE",
            "NOTICE.txt",
            "lib/neug.dart",
            "example/create_mobile_demo.sh",
            "example/mobile_smoke.dart",
        ):
            (sdk / path).parent.mkdir(exist_ok=True)
            (sdk / path).touch()
        (sdk / "pubspec.yaml").write_text("name: neug\nversion: 0.1.0\n")
        (sdk / "NEUG_VERSION").write_text(self.version)
        subprocess.run(["git", "init", "-q"], cwd=sdk, check=True)
        subprocess.run(["git", "add", "."], cwd=sdk, check=True)
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=test",
                "-c",
                "user.email=test@example.org",
                "commit",
                "-qm",
                "SDK fixture",
            ],
            cwd=sdk,
            check=True,
        )
        checkout = patch.multiple(mobile, SDK=sdk, ROOT=sdk)
        checkout.start()
        self.addCleanup(checkout.stop)
        for target, name in mobile.TARGETS.items():
            path = self.native / target / name
            path.parent.mkdir(parents=True)
            if target.startswith("ios"):
                platform = 2 if target.endswith("device") else 7
                header = struct.pack("<8I", 0xFEEDFACF, 0x0100000C, 0, 6, 1, 24, 0, 0)
                data = header + struct.pack("<6I", 0x32, 24, platform, 0, 0, 0)
            else:
                machine = 183 if target.endswith("arm64") else 62
                data = b"\x7fELF\x02\x01".ljust(16, b"\0") + struct.pack(
                    "<HH", 3, machine
                )
            path.write_bytes(data.ljust(64, b"\0"))
            path.with_name("libraries.json").write_text(json.dumps([name]))

    def test_round_trip_and_release_checks(self):
        mobile.build(self.archive, self.native, self.version)
        root = mobile.extract_package(self.archive, self.root / "unpacked")
        mobile.validate(root, self.version)
        self.assertFalse((root / "LICENSE").is_symlink())
        with patch.object(mobile, "revision", return_value="0" * 40):
            with self.assertRaisesRegex(ValueError, "different Dart SDK"):
                mobile.validate(root, self.version)
        with patch.object(
            mobile,
            "revision",
            side_effect=[mobile.revision(mobile.SDK), "other-commit"],
        ):
            with self.assertRaisesRegex(ValueError, "release commit"):
                mobile.validate(root, self.version)
        (root / "lib/neug.dart").write_text("changed")
        with self.assertRaisesRegex(ValueError, "checksum mismatch"):
            mobile.validate(root, self.version)
        with patch(
            "sys.argv", ["package_mobile", "verify", "--directory", str(self.root)]
        ):
            Path(str(self.archive) + ".sha256").write_text("wrong")
            with self.assertRaisesRegex(ValueError, "archive checksum"):
                mobile.main()

    def test_release_version_and_reproducible_retry(self):
        mobile.build(self.archive, self.native, self.version)
        digest = mobile.sha256(self.archive)
        root = mobile.extract_package(self.archive, self.root / "check")
        self.assertIn("version: 1.2.3", (root / "pubspec.yaml").read_text())
        self.assertIn("version: 0.1.0", (mobile.SDK / "pubspec.yaml").read_text())
        mobile.build(self.archive, self.native, self.version)
        self.assertEqual(digest, mobile.sha256(self.archive))

    def test_dirty_sdk(self):
        (mobile.SDK / "lib/neug.dart").write_text("modified")
        with self.assertRaisesRegex(ValueError, "Uncommitted"):
            mobile.build(self.archive, self.native, self.version)

    def test_swapped_or_missing_library(self):
        simulator = self.native / "ios_arm64_simulator/libneug.dylib"
        device = self.native / "ios_arm64_device/libneug.dylib"
        simulator.write_bytes(device.read_bytes())
        with self.assertRaisesRegex(ValueError, "ios_arm64_simulator"):
            mobile.build(self.archive, self.native, self.version)
        self.assertFalse(self.archive.exists())
        simulator.unlink()
        with self.assertRaises(FileNotFoundError):
            mobile.build(self.archive, self.native, self.version)
