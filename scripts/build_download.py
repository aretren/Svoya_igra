"""Build the clean, downloadable game archive for GitHub Pages.

The archive contains only approved runtime files; it never includes local media,
user-created questions, session data, git history, or development credentials.
"""
import argparse
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
FILES = (
    "README.md", "start.bat", "server.py", "game.py", "qr.py", "lan.py",
    "static/index.html", "static/style.css", "static/app.js",
    "packs/demo.json", "packs/newyear_1.json", "packs/newyear_2.json", "packs/newyear_3.json", "packs/SOURCES.md", "media/.gitkeep",
)

def build(version="0.7"):
    if not version or not all(c in "0123456789." for c in version):
        raise ValueError("Invalid version")
    destination = ROOT / "docs" / "downloads" / f"efir-v{version}.zip"
    destination.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(destination, "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
        for name in FILES:
            path = ROOT / name
            info = ZipInfo(f"Efir-v{version}/{name}", date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, path.read_bytes(), compresslevel=9)
    with ZipFile(destination) as archive:
        assert archive.testzip() is None
        assert len(archive.namelist()) == len(FILES)
    print(f"{destination.relative_to(ROOT)}: {destination.stat().st_size} bytes")
    return destination

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default="0.7")
    build(parser.parse_args().version)
