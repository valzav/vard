"""The loader of a model: the order in which it reads the files that a file imports, the
text that stands for a file, and a chain of imports longer than Python's limit of
nested calls."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from test_let_chains import SIZE, imports

from vard import application

FILES = {
    "top.vard": 'from "left.vard" import l\nfrom "right.vard" import r\ndescribe Top\n',
    "left.vard": 'from "base.vard" import b\ndescribe Left\nlet l = b\n',
    "right.vard": 'from "extra.vard" import e\nfrom "base.vard" import b\n'
    "describe Right\nlet r = e + b\n",
    "extra.vard": "describe Extra\nlet e = 1\n",
    "base.vard": "describe Base\nlet b = 1\n",
}


class Load(unittest.TestCase):
    def load(
        self, files: dict[str, str], entry: str, edited: dict[str, str] | None = None
    ) -> application.Model:
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in files.items():
                Path(tmp, name).write_text(text)
            return application.load(
                str(Path(tmp, entry)),
                edited={str(Path(tmp, k)): v for k, v in (edited or {}).items()},
            )

    def test_a_file_stands_after_the_files_that_it_imports(self):
        # In the order of the imports, and a file that two files import once, where
        # the first reaches it.
        model = self.load(FILES, "top.vard")
        names = [Path(path).name for path in model.files]
        self.assertEqual(
            names, ["base.vard", "left.vard", "extra.vard", "right.vard", "top.vard"]
        )

    def test_an_edited_text_stands_for_an_imported_file(self):
        model = self.load(
            FILES, "top.vard", {"base.vard": "describe Base\nlet b = 2\n"}
        )
        base = next(s for path, s in model.files.items() if path.endswith("base.vard"))
        self.assertEqual(base.source_lines, ["describe Base", "let b = 2"])

    def test_a_chain_longer_than_the_limit_loads(self):
        model = self.load(imports(SIZE), "root.vard")
        names = [Path(path).name for path in model.files]
        parts = [f"part-{i}.vard" for i in range(SIZE - 1, -1, -1)]
        self.assertEqual(names, [*parts, "root.vard"])


if __name__ == "__main__":
    unittest.main()
