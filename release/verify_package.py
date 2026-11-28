"""Exercise install, update and uninstall against an isolated Windows layout."""

import argparse
from hashlib import file_digest
import json
from pathlib import Path
from shutil import copyfile
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from build_package import GAME_ARCHIVE, PROJECT


def run_setup(setup, action, game, expected, expected_message=""):
    result = subprocess.run(
        [
            "powershell.exe", "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-File", str(setup), "-Action", action, "-GameDirectory", str(game),
            "-NonInteractive",
        ],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
    )
    print(f"{action} {game.name}: {result.returncode}\n{result.stdout.strip()}", flush=True)
    if result.returncode != expected or expected_message not in result.stdout:
        raise RuntimeError("Unexpected installer result")
    assert not (game / "hon-zh-cn.setup.lock").exists()
    assert not list(game.glob("hon-zh-cn.pending.*"))
    assert not list(game.glob("hon-zh-cn.previous.*"))


def make_layout(root):
    (root / "bin").mkdir(parents=True)
    (root / "heroes of newerth").mkdir()
    (root / "bin" / "juvio.exe").write_bytes(b"Installer test placeholder")
    return root / "heroes of newerth" / "resources0.jz"


def verify(package):
    launcher = PROJECT.parent / "bin" / "juvio.exe"
    original = (GAME_ARCHIVE.stat().st_mtime_ns, launcher.stat().st_mtime_ns)
    with TemporaryDirectory(dir=PROJECT.parent.parent, prefix=".hon-install-test-") as folder:
        workspace = Path(folder)
        bundle = workspace / "package"
        with ZipFile(package) as archive:
            if corrupt := archive.testzip():
                raise ValueError(f"Bad ZIP member: {corrupt}")
            archive.extractall(bundle)
        setup = bundle / "setup.ps1"
        manifest = json.loads((bundle / "package.json").read_text(encoding="utf-8"))

        wrong = workspace / "different game version"
        make_layout(wrong).write_bytes(b"different game version")
        run_setup(setup, "Install", wrong, 1, "requires the supported HoN")
        assert not (wrong / "hon-zh-cn").exists()

        game = workspace / "game with spaces"
        copyfile(GAME_ARCHIVE, make_layout(game))
        run_setup(setup, "Install", game, 0)
        target = game / "hon-zh-cn"
        installed = json.loads((target / "installed-package.json").read_text(encoding="utf-8-sig"))
        assert installed == manifest
        with (target / "resources0.jz").open("rb") as stream:
            assert file_digest(stream, "sha256").hexdigest() == manifest["files"]["resources0.jz"]

        payload = bundle / "payload" / "Play-zh-CN.cmd"
        original_launch = payload.read_bytes()
        payload.write_bytes(b"corrupted download")
        run_setup(setup, "Install", game, 1, "expected package contents")
        assert (target / payload.name).read_bytes() == original_launch
        payload.write_bytes(original_launch)

        run_setup(setup, "Install", game, 0)
        user_file = target / "user-note.txt"
        user_file.write_text("Keep this file.", encoding="utf-8")
        run_setup(setup, "Uninstall", game, 1, "contains user files")
        assert user_file.read_text(encoding="utf-8") == "Keep this file."
        user_file.unlink()

        run_setup(setup, "Uninstall", game, 0)
        assert not target.exists()
        run_setup(setup, "Uninstall", game, 0)
    assert original == (GAME_ARCHIVE.stat().st_mtime_ns, launcher.stat().st_mtime_ns)
    print("Installer checks passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    verify(parser.parse_args().package.resolve())
