"""Assemble and validate the NeuG Flutter SDK with four native builds."""

import argparse
import gzip
import json
import os
import re
import struct
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

SDK = Path(__file__).resolve().parents[1]
ROOT = Path(os.environ.get("NEUG_ROOT", SDK.parent)).resolve()
# Reuse the matching core checkout's archive safety and checksum checks.
sys.path.insert(0, str(ROOT / "scripts"))
from package_c_api import extract_package, sha256
from release_c_api import version_number


def revision(repo):
    return subprocess.check_output(
        ["git", "-C", repo, "rev-parse", "HEAD"], text=True
    ).strip()


def release_pubspec(version):
    original = (SDK / "pubspec.yaml").read_text()
    updated, count = re.subn(
        r"^version: .*?$", f"version: {version}", original, flags=re.M
    )
    if count != 1 or "name: neug" not in original.splitlines():
        raise ValueError("Expected the neug package with a single version")
    return updated


TARGETS = {
    "android_arm64": "libneug.so",
    "android_x64": "libneug.so",
    "ios_arm64_device": "libneug.dylib",
    "ios_arm64_simulator": "libneug.dylib",
}


def check_library(target, path):
    with path.open("rb") as stream:
        header = stream.read(32)
        if len(header) != 32:
            raise ValueError(f"Truncated native library: {path}")
        if target.startswith("android"):
            machine = 183 if target == "android_arm64" else 62
            if header[:6] == b"\x7fELF\x02\x01" and struct.unpack_from(
                "<HH", header, 16
            ) == (3, machine):
                return
        else:
            magic, cpu, _, filetype, commands = struct.unpack_from("<5I", header)
            if (magic, cpu, filetype) != (0xFEEDFACF, 0x0100000C, 6):
                raise ValueError(f"Expected an ARM64 Mach-O dynamic library: {path}")
            # LC_BUILD_VERSION distinguishes an iPhone library from a simulator build.
            for _ in range(commands):
                cmd, size = struct.unpack("<II", stream.read(8))
                if size < 8:
                    break
                if cmd == 0x32:
                    platform = struct.unpack("<I", stream.read(4))[0]
                    if platform == (2 if target.endswith("device") else 7):
                        return
                    break
                stream.seek(size - 8, 1)
    raise ValueError(f"Unexpected native library for {target}: {path}")


def payload(native):
    files = {
        "pubspec.yaml": SDK / "pubspec.yaml",
        "LICENSE": ROOT / "LICENSE",
        "NOTICE.txt": ROOT / "NOTICE.txt",
        "README.md": SDK / "README.md",
        "example/create_mobile_demo.sh": SDK / "example/create_mobile_demo.sh",
        "example/mobile_smoke.dart": SDK / "example/mobile_smoke.dart",
    }
    for directory in ("hook", "lib"):
        for path in (SDK / directory).rglob("*.dart"):
            files[path.relative_to(SDK).as_posix()] = path
    for target, name in TARGETS.items():
        for filename in (name, "libraries.json"):
            files[f"native/{target}/{filename}"] = native / target / filename
    return files


def validate(root, version):
    metadata = json.loads((root / "manifest.json").read_text())
    if metadata["version"] != version or not re.search(
        rf"^version: {re.escape(version)}$", (root / "pubspec.yaml").read_text(), re.M
    ):
        raise ValueError("Mobile SDK version mismatch")
    if metadata.get("dart_sdk_commit") != revision(SDK):
        raise ValueError("Mobile archive uses a different Dart SDK revision")
    if metadata["commit"] != revision(ROOT):
        raise ValueError("Mobile SDK does not match the clean release commit")
    sources = payload(root / "native")
    names = set(sources)
    actual = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
    if actual != names | {"manifest.json"} or set(metadata["files"]) != names:
        raise ValueError("Unexpected mobile SDK files")
    if (root / "pubspec.yaml").read_text() != release_pubspec(version):
        raise ValueError("Unexpected Dart package metadata")
    for name, digest in metadata["files"].items():
        if sha256(root / name) != digest or (
            name != "pubspec.yaml"
            and not name.startswith("native/")
            and sha256(sources[name]) != digest
        ):
            raise ValueError(f"File checksum mismatch: {name}")
    for target, name in TARGETS.items():
        directory = root / "native" / target
        if json.loads((directory / "libraries.json").read_text()) != [name]:
            raise ValueError(f"Invalid library list for {target}")
        check_library(target, directory / name)


def build(archive, native, version):
    for repo in (SDK, ROOT):
        if subprocess.check_output(["git", "-C", repo, "status", "--porcelain"]):
            raise ValueError(f"Uncommitted changes in {repo}")
    archive.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=archive.parent) as tmp:
        files = payload(native)
        files["pubspec.yaml"] = Path(tmp) / "pubspec.yaml"
        files["pubspec.yaml"].write_text(release_pubspec(version))
        metadata = {
            "version": version,
            "dart_sdk_commit": revision(SDK),
            "commit": revision(ROOT),
            "files": {name: sha256(path) for name, path in files.items()},
        }
        manifest = Path(tmp) / "manifest.json"
        manifest.write_text(json.dumps(metadata, indent=2) + "\n")
        files["manifest.json"] = manifest
        output = Path(tmp) / archive.name
        # Identical inputs must produce the same checksum on a release retry.
        with output.open("wb") as raw, gzip.GzipFile(
            filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=6
        ) as stream, tarfile.open(fileobj=stream, mode="w") as tar:
            for name, path in sorted(files.items()):
                info = tarfile.TarInfo(f"{archive.name[:-7]}/{name}")
                info.size = path.stat().st_size
                info.mode = 0o755 if name.endswith(".sh") else 0o644
                with path.open("rb") as data:
                    tar.addfile(info, data)
        validate(extract_package(output, Path(tmp) / "check"), version)
        checksum = Path(str(output) + ".sha256")
        checksum.write_text(f"{sha256(output)}  {archive.name}\n")
        output.replace(archive)
        checksum.replace(str(archive) + ".sha256")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["build", "verify"])
    parser.add_argument("--directory", type=Path, default=ROOT / "build/mobile-dist")
    parser.add_argument("--native", type=Path, default=SDK / "native")
    parser.add_argument("--extract-to", type=Path)
    args = parser.parse_args()
    version = version_number((ROOT / "NEUG_VERSION").read_text().strip())
    archive = args.directory / f"neug-dart-sdk-{version}-mobile.tar.gz"
    if args.command == "build":
        build(archive, args.native, version)
    else:
        checksum = Path(str(archive) + ".sha256")
        if checksum.read_text().split() != [sha256(archive), archive.name]:
            raise ValueError("Mobile archive checksum mismatch")
        destination = args.extract_to
        if destination:
            destination.parent.mkdir(parents=True, exist_ok=True)
            if destination.exists() and any(destination.iterdir()):
                raise ValueError("Extraction directory must be empty")
        with tempfile.TemporaryDirectory(
            dir=destination.parent if destination else None
        ) as tmp:
            staging = Path(tmp) / "unpacked"
            root = extract_package(archive, staging)
            if root.name != archive.name[:-7]:
                raise ValueError("Unexpected mobile SDK directory")
            validate(root, version)
            if destination:
                staging.replace(destination)
    print(archive)


if __name__ == "__main__":
    main()
