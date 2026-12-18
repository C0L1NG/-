"""Export an immutable demo from committed UI files without touching showcase-site."""

import argparse
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]


def build(destination: Path):
    if destination.exists():
        raise FileExistsError(f"Choose a new output directory: {destination}")
    revision = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
    ).strip()
    with tempfile.TemporaryDirectory(prefix="folio-showcase-") as folder:
        work = Path(folder)
        archive = work / "inputs.zip"
        subprocess.run(
            [
                "git",
                "archive",
                "--format=zip",
                "-o",
                str(archive),
                revision,
                "web",
                "design",
                "scripts",
                "showcase-template",
                "package.json",
            ],
            cwd=ROOT,
            check=True,
        )
        with ZipFile(archive) as bundle:
            bundle.extractall(work)
        for script in (
            ["scripts/prepare-showcase.mjs"],
            ["scripts/sync-showcase.mjs", "--check"],
        ):
            subprocess.run(["node", *script], cwd=work, check=True)
        site = work / "showcase-site"
        for target, source in [(work, ROOT), (site, ROOT / "web")]:
            (target / "node_modules").symlink_to(
                source / "node_modules", target_is_directory=True
            )
        release = json.dumps({"commit": revision, "mode": "demo"}) + "\n"
        (site / "public" / "release.json").write_text(release)
        subprocess.run(
            ["node", "node_modules/next/dist/bin/next", "build", "--webpack"],
            cwd=site,
            check=True,
            env={**os.environ, "NEXT_TELEMETRY_DISABLED": "1"},
        )
        output = site / "out"
        if (output / "release.json").read_text() != release:
            raise RuntimeError("Wrong release revision")
        for page in (
            "index.html",
            "agent/index.html",
            "admin/pc/index.html",
            "admin/mobile/index.html",
        ):
            if not (output / page).is_file():
                raise RuntimeError(f"Missing page: {page}")
        shutil.copytree(output, destination)
        print(f"Exported {revision} to {destination}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    build(parser.parse_args().destination.resolve())
