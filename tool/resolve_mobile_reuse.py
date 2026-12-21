"""Find a successful Dart dry run with matching sources and live SDK artifacts."""

import datetime
import json
import os
import subprocess
import tempfile
from pathlib import Path


def api(path):
    return json.loads(
        subprocess.check_output(["gh", "api", path], text=True, stderr=subprocess.PIPE)
    )


def pages(path, key):
    page = 1
    while True:
        rows = api(f"{path}{'&' if '?' in path else '?'}per_page=100&page={page}")[key]
        yield from rows
        if len(rows) < 100:
            return
        page += 1


def find_run(repo, expected):
    cutoff = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=7)
    runs = pages(
        f"repos/{repo}/actions/workflows/release.yml/runs?event=workflow_dispatch"
        f"&status=success&created=%3E%3D{cutoff.date().isoformat()}",
        "workflow_runs",
    )
    for run in runs:
        created = datetime.datetime.fromisoformat(
            run["created_at"].replace("Z", "+00:00")
        )
        if created < cutoff:
            continue
        if (
            run.get("event") != "workflow_dispatch"
            or run.get("conclusion") != "success"
        ):
            continue
        run_id = run["id"]
        try:
            names = {
                a["name"]
                for a in pages(
                    f"repos/{repo}/actions/runs/{run_id}/artifacts", "artifacts"
                )
                if not a.get("expired")
            }
            manifest = f"mobile-reuse-manifest-{run_id}"
            if not {manifest, f"mobile-sdk-{run_id}"} <= names:
                continue
            with tempfile.TemporaryDirectory() as directory:
                subprocess.run(
                    [
                        "gh",
                        "run",
                        "download",
                        str(run_id),
                        "--repo",
                        repo,
                        "--name",
                        manifest,
                        "--dir",
                        directory,
                    ],
                    check=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
                recorded = json.loads((Path(directory) / "reuse.json").read_text())
            if recorded == expected:
                return str(run_id)
        except (subprocess.SubprocessError, OSError, ValueError, KeyError):
            continue
    return ""


def main():
    result = ""
    try:
        result = find_run(
            "neug-ai/neug-dart",
            {
                "core_commit": os.environ["CORE_COMMIT"],
                "dart_sdk_commit": os.environ["DART_COMMIT"],
                "version": os.environ["VERSION"],
            },
        )
    except (subprocess.SubprocessError, OSError, ValueError, KeyError):
        print("Reuse lookup unavailable; building the mobile SDK in this run.")
    with open(os.environ["GITHUB_OUTPUT"], "a") as output:
        output.write(f"reuse_run_id={result}\n")


if __name__ == "__main__":
    main()
