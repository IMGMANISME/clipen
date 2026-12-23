"""Pin the ffmpeg build Clipen downloads on Windows: Gyan Doshi's essentials build from a versioned release.

Usage: python scripts/pin_ffmpeg_windows.py [--tag 8.0.1] [--write]

Picks the newest release of GyanD/codexffmpeg whose tag is a plain version (or the one given), downloads its
essentials zip, records its size and SHA-256 and where ffmpeg.exe and ffprobe.exe sit inside it, then unpacks
both into a temporary folder and checks that they have what Clipen uses (and which graphics-card encoders
they carry). Prints the pin; --write saves it to src/clipen/ffmpeg_windows.json. Run on Windows.
"""

import argparse
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

REPOSITORY = "GyanD/codexffmpeg"
PIN = Path(__file__).resolve().parents[1] / "src" / "clipen" / "ffmpeg_windows.json"
# What Clipen's renders, previews, exports and sound use; a build missing any is refused.
ENCODERS = ("libx264", "aac", "prores_ks", "png")
FILTERS = ("overlay", "loudnorm", "ebur128", "sidechaincompress", "subtitles", "scale", "fps")
# Graphics-card encoders, reported for the hardware-encoding work; none is required.
HARDWARE = ("h264_nvenc", "h264_qsv", "h264_amf", "hevc_nvenc")


def _get(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "clipen-pin", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tag")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()

    releases = json.loads(_get(f"https://api.github.com/repos/{REPOSITORY}/releases?per_page=30"))
    plain = [r for r in releases if not r["prerelease"] and re.fullmatch(r"\d+\.\d+(\.\d+)?", r["tag_name"])]
    release = next((r for r in plain if r["tag_name"] == args.tag), None) if args.tag else (plain[0] if plain else None)
    if release is None:
        print(f"no release found (tags seen: {[r['tag_name'] for r in releases[:10]]})", file=sys.stderr)
        return 1
    tag = release["tag_name"]
    name = f"ffmpeg-{tag}-essentials_build.zip"
    asset = next((a for a in release["assets"] if a["name"] == name), None)
    if asset is None:
        print(f"{tag} has no {name}: {[a['name'] for a in release['assets']]}", file=sys.stderr)
        return 1
    url = f"https://github.com/{REPOSITORY}/releases/download/{tag}/{name}"
    print(f"release {tag}, published {release['published_at']}, {asset['size']:,} bytes")

    with tempfile.TemporaryDirectory() as directory:
        archive = Path(directory) / name
        digest = hashlib.sha256()
        request = urllib.request.Request(url, headers={"User-Agent": "clipen-pin"})
        with urllib.request.urlopen(request, timeout=60) as response, archive.open("wb") as output:
            while block := response.read(1024 * 1024):
                digest.update(block)
                output.write(block)
        size = archive.stat().st_size
        sha256 = digest.hexdigest()
        published = (asset.get("digest") or "").removeprefix("sha256:")
        if published and published != sha256:
            print(f"SHA-256 differs from GitHub's: {sha256} vs {published}", file=sys.stderr)
            return 1
        with zipfile.ZipFile(archive) as bundle:
            members = {}
            for tool in ("ffmpeg.exe", "ffprobe.exe"):
                found = [n for n in bundle.namelist() if n.endswith(f"/bin/{tool}")]
                if len(found) != 1:
                    print(f"{tool}: expected one in the archive, found {found}", file=sys.stderr)
                    return 1
                members[tool] = found[0]
                (Path(directory) / tool).write_bytes(bundle.read(found[0]))
        ffmpeg = str(Path(directory) / "ffmpeg.exe")
        encoders = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
        filters = subprocess.run([ffmpeg, "-hide_banner", "-filters"], capture_output=True, text=True).stdout
        version = subprocess.run([ffmpeg, "-hide_banner", "-version"], capture_output=True, text=True).stdout
        probe = subprocess.run([str(Path(directory) / "ffprobe.exe"), "-version"], capture_output=True, text=True)

    def has(listing: str, item: str) -> bool:
        return any(len(line.split()) > 1 and line.split()[1] == item for line in listing.splitlines())

    missing = [e for e in ENCODERS if not has(encoders, e)] + [f for f in FILTERS if not has(filters, f)]
    print(version.splitlines()[0] if version else "ffmpeg did not run")
    print(f"ffprobe runs: {probe.returncode == 0}")
    print(f"graphics-card encoders: {[e for e in HARDWARE if has(encoders, e)]}")
    if missing or probe.returncode != 0:
        print(f"missing what Clipen uses: {missing}", file=sys.stderr)
        return 1
    pin = {"version": tag, "url": url, "size": size, "sha256": sha256, "members": members}
    text = json.dumps(pin, indent=2) + "\n"
    print(text)
    if args.write:
        PIN.write_text(text, encoding="utf-8")
        print(f"written to {PIN}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
