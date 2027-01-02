"""An AI that opens pictures itself has to show that it saw each of them. No paid AI: agy here is a small script."""

import json
import stat
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from clipen.providers import CodexAttempt, ProviderPicturesUnseen
from clipen.providers.antigravity import AntigravityExecAdapter

AGY = """#!{python}
import json, re, sys
from pathlib import Path
sys.path.insert(0, {src!r})
from clipen.providers.seen_pictures import number
if "--json-schema" not in sys.argv:
    sys.exit(1)  # On a Mac it is first tried whether the program starts at all: that is no question about the pictures.
words = " ".join(sys.argv)
for named in re.findall(r"\\S*provider-prompt-\\S+?\\.md", words):
    words += Path(named).read_text(encoding="utf-8")
pages = sorted({{(int(a), b) for a, b in re.findall(r"page-(\\d+)-(\\S+?)\\.png", words)}})
tries = Path({root!r}) / "tries"
tries.write_text((tries.read_text() if tries.exists() else "") + "x")
lost = {lost} if len(tries.read_text()) <= {bad} else 0
rows = [{{"page": n, "number": "" if n <= lost else number(attempt, n), "shows": "a room"}} for n, attempt in pages]
schema = json.loads(sys.argv[sys.argv.index("--json-schema") + 1])
assert schema["required"][0] == "pictures" and schema["properties"]["pictures"]["minItems"] == len(pages)
print(json.dumps({{"event": "result", "result": {{"status": "SUCCESS", "structured_output": {{"pictures": rows, "said": "seen"}}}}}}))
"""


class SeenPicturesTests(unittest.TestCase):
    def asked(self, lost, bad):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        attempts, script = root / "attempts", root / "agy"
        attempts.mkdir(mode=0o700)
        src = str(Path(__file__).resolve().parents[2] / "src")
        script.write_text(AGY.format(python=sys.executable, src=src, root=str(root), lost=lost, bad=bad))
        script.chmod(script.stat().st_mode | stat.S_IXUSR)
        workspace = attempts / "viewer_1"
        workspace.mkdir(mode=0o700)
        schema = workspace / "schema.json"
        schema.write_text(
            json.dumps({"type": "object", "properties": {"said": {"type": "string"}}, "required": ["said"], "additionalProperties": False})
        )
        images = []
        for n in range(1, 4):
            Image.new("RGB", (320, 200), (n * 60, 90, 90)).quantize(16).save(workspace / f"film-{n}.png")
            images.append(workspace / f"film-{n}.png")
        self.root, self.workspace = root, workspace
        adapter = AntigravityExecAdapter(attempts, script)
        return adapter.execute(CodexAttempt("viewer_1", workspace, schema, "Watch.", timeout_seconds=30, images=tuple(images)))

    def tries(self):
        return len((self.root / "tries").read_text())

    def test_every_picture_seen_is_an_answer(self):
        self.assertEqual(self.asked(0, 0).payload, {"said": "seen"})
        self.assertEqual(self.tries(), 1)
        with Image.open(self.workspace / "page-1-viewer_1.png") as page:
            self.assertGreater(page.height, 200)

    def test_an_answer_about_the_last_pictures_only_is_asked_again(self):
        self.assertEqual(self.asked(2, 1).payload, {"said": "seen"})
        self.assertEqual(self.tries(), 2)

    def test_twice_without_seeing_is_no_answer(self):
        with self.assertRaises(ProviderPicturesUnseen) as unseen:
            self.asked(2, 9)
        self.assertEqual((unseen.exception.pages, unseen.exception.count), ((1, 2), 3))
        self.assertEqual(self.tries(), 2)


if __name__ == "__main__":
    unittest.main()
