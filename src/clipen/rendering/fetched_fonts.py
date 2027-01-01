"""Open fonts the AI asks for by name: fetched once from Google Fonts and kept on this Mac.

Pages stay offline: Clipen downloads the font file itself, checks it is openly licensed
(OFL, Apache or UFL, which allow it in a film), and serves it to the page from
https://clipen.local/fonts/fetched/<folder>/<file> like the fonts it carries.
"""

import hashlib
import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

SOURCE = "https://raw.githubusercontent.com/google/fonts/main"
LICENSES = {"ofl": "OFL-1.1", "apache": "Apache-2.0", "ufl": "UFL-1.0"}
MAX_FONT_BYTES = 40_000_000


class FontUnavailable(RuntimeError):
    offline = False


def _offline():
    error = FontUnavailable("連不上 Google Fonts，請確認網路後再試。")
    error.offline = True
    return error


def root():
    configured = os.environ.get("CLIPEN_FONT_CACHE")
    if configured:
        return Path(configured)
    from clipen.bootstrap import clipen_data_root

    return clipen_data_root() / "fonts"


def folder_name(family):
    return re.sub(r"[^a-z0-9]", "", family.lower())


def available():
    """Fonts fetched so far, by family: {"path": "<folder>/<file>", "license": ...}."""
    found = {}
    base = root()
    if not base.is_dir():
        return found
    for record in sorted(base.glob("*/font.json")):
        try:
            entry = json.loads(record.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if (base / entry.get("path", "")).is_file():
            found[entry["family"]] = entry
    return found


def _get(url, urlopen):
    try:
        with urlopen(url, timeout=30) as response:
            return response.read(MAX_FONT_BYTES + 1)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise FontUnavailable(f"下載字型失敗（HTTP {error.code}）") from error
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise _offline() from error


def _metadata(text):
    """The family name and its font files from a METADATA.pb, without a protobuf parser."""
    name = re.search(r'^name: "([^"]+)"', text, re.MULTILINE)
    files = []
    for block in re.findall(r"fonts \{(.*?)\}", text, re.DOTALL):
        filename = re.search(r'filename: "([^"]+)"', block)
        if filename:
            style = re.search(r'style: "([^"]+)"', block)
            weight = re.search(r"weight: (\d+)", block)
            files.append(
                (filename.group(1), style.group(1) if style else "normal", int(weight.group(1)) if weight else 400)
            )
    return (name.group(1) if name else None), files


def fetch(family, urlopen=urllib.request.urlopen):
    """Fetch one open font family (its upright face) and return its entry, or raise FontUnavailable."""
    family = family.strip()
    folder = folder_name(family)
    if not folder:
        raise FontUnavailable("字型名稱不正確。")
    known = available()
    if family in known:
        return known[family]
    for directory, license_name in LICENSES.items():
        page = _get(f"{SOURCE}/{directory}/{folder}/METADATA.pb", urlopen)
        if page is None:
            continue
        name, files = _metadata(page.decode("utf-8", "replace"))
        upright = [f for f in files if f[1] == "normal"] or files
        if not name or not upright:
            break
        # A variable font carries every weight; otherwise the regular weight.
        chosen = next((f for f in upright if "[" in f[0]), None) or min(upright, key=lambda f: abs(f[2] - 400))
        data = _get(f"{SOURCE}/{directory}/{folder}/{chosen[0]}", urlopen)
        if not data or len(data) > MAX_FONT_BYTES:
            raise FontUnavailable("字型檔案太大或無法下載。")
        target = root() / folder
        target.mkdir(parents=True, exist_ok=True)
        (target / ".part").write_bytes(data)
        os.replace(target / ".part", target / chosen[0])
        entry = {
            "family": name,
            "path": f"{folder}/{chosen[0]}",
            "license": license_name,
            "variable": "[" in chosen[0],
            "sha256": hashlib.sha256(data).hexdigest(),
            "source": f"https://fonts.google.com/specimen/{name.replace(' ', '+')}",
        }
        (target / "font.json").write_text(json.dumps(entry, ensure_ascii=False), encoding="utf-8")
        return entry
    raise FontUnavailable(
        f"Google Fonts 找不到開源授權的「{family}」，請確認名稱（例如 Noto Serif TC、LXGW WenKai TC）。"
    )


def faces_css():
    """@font-face rules for every fetched font, as pages load them."""
    return "".join(
        f'@font-face {{ font-family: "{family}"; src: url(https://clipen.local/fonts/fetched/{entry["path"]});'
        + (" font-weight: 1 1000;" if entry.get("variable") else "")
        + " }\n"
        for family, entry in available().items()
    )
