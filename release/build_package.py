"""Assemble a Windows installation ZIP from the built 0.13.5 language resources."""

import argparse
from hashlib import file_digest
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile


RELEASE = Path(__file__).resolve().parent
PROJECT = RELEASE.parent
GAME_ARCHIVE = PROJECT.parent / "heroes of newerth" / "resources0.jz"


def sha256(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def package(output, game_archive):
    patch = PROJECT / "resources0.jz"
    with ZipFile(patch) as archive:
        if corrupt := archive.testzip():
            raise ValueError(f"Damaged patch archive: {corrupt}")
        if "stringtables/entities_zh.str" not in archive.namelist():
            raise ValueError("The archive does not contain the Chinese entity table")
    payload = {path.name: path for path in (
        patch, PROJECT / "Play-zh-CN.cmd", RELEASE / "Noto-Sans-SC-OFL.txt",
    )}
    print("Fingerprinting the installed 0.13.5 game archive.", flush=True)
    manifest = {
        "packageId": "hon-reborn-zh-cn",
        "format": 1,
        "gameVersion": "0.13.5",
        "base": {"length": game_archive.stat().st_size, "sha256": sha256(game_archive)},
        "files": {name: sha256(path) for name, path in payload.items()},
    }
    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=output.parent, delete=False) as stream:
        temporary = Path(stream.name)
    try:
        with ZipFile(temporary, "w", compression=ZIP_DEFLATED, compresslevel=6) as archive:
            for name in ("install.cmd", "uninstall.cmd", "setup.ps1", "使用说明.txt"):
                archive.write(RELEASE / name, name)
            archive.writestr("package.json", json.dumps(manifest, indent=2) + "\n")
            for name, path in payload.items():
                archive.write(path, "payload/" + name)
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
    print(f"{output} ({output.stat().st_size:,} bytes)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--game-archive", type=Path, default=GAME_ARCHIVE,
        help="path to resources0.jz from the installed game",
    )
    arguments = parser.parse_args()
    if not arguments.game_archive.is_file():
        parser.error("pass --game-archive with the installed game's resources0.jz")
    package(arguments.output, arguments.game_archive)
