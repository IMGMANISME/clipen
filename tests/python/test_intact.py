"""Damaged or missing files of an installed package are found from what pip noted, and name only that package."""

import base64
import hashlib
import tempfile
import unittest
from pathlib import Path

from clipen.intact import broken_packages, required
from clipen.places import WINDOWS


def install(environment, name, files):
    library = environment / ("Lib/site-packages" if WINDOWS else "lib/python3.12/site-packages")
    info = library / f"{name}-1.0.dist-info"
    info.mkdir(parents=True)
    rows = []
    for relative, body in files.items():
        path = library / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
        rows.append(
            f"{relative},sha256={base64.urlsafe_b64encode(hashlib.sha256(body).digest()).rstrip(b'=').decode()},{len(body)}"
        )
    rows.append(f"{info.name}/RECORD,,")
    rows.append(f"{name}/__pycache__/made_later.pyc,,")
    (info / "RECORD").write_text("\n".join(rows) + "\n", encoding="utf-8")
    return library


class IntactTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.environment = Path(temporary.name)
        self.library = install(self.environment, "my_tensors", {"my_tensors/core.py": b"a", "my_tensors/lib.so": b"bb"})
        install(self.environment, "words", {"words/__init__.py": b""})

    def test_whole_packages_pass(self):
        found, bad = broken_packages(self.environment, ["My.Tensors", "words"])
        self.assertEqual((found.files, found.bytes, bad), (3, 3, {}))

    def test_a_changed_or_missing_file_names_its_package(self):
        (self.library / "my_tensors/lib.so").write_bytes(b"xx")
        (self.library / "my_tensors/core.py").unlink()
        found, bad = broken_packages(self.environment, ["my-tensors", "words", "gone"])
        self.assertEqual(bad, {"my-tensors": ["my_tensors/core.py", "my_tensors/lib.so"], "gone": []})
        self.assertEqual(found.broken, ["gone", "my-tensors"])

    def test_the_pinned_line_is_what_installs_a_package_again(self):
        listed = self.environment / "requirements.txt"
        listed.write_text(
            "# x\n--index-url https://example\nMy_Tensors==1.0  # why\nwords[extra]>=1\n", encoding="utf-8"
        )
        self.assertEqual(required(listed), {"my-tensors": "My_Tensors==1.0", "words": "words[extra]>=1"})


if __name__ == "__main__":
    unittest.main()
