"""The build step of the package: the parser table (src/vard/grammar.py).

The table is the parser that Lark builds from the grammar, so that no command builds it. The Python of the build has the Lark that pyproject.toml pins in the build requirements. The table names the classes of vard.grammar by that name, so the step imports the module and does not run its file. The step runs in every build of a wheel, because the table also depends on the Lark of that Python; a source distribution holds no table. It writes the table into the package folder of the sources, where a wheel takes it from and where an editable install reads it.
"""

from __future__ import annotations

import sys
from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class TableHook(BuildHookInterface):
    def initialize(self, version: str, build_data: dict) -> None:
        sources = Path(self.root, "src")
        sys.path.insert(0, str(sources))
        try:
            from vard import grammar
        finally:
            sys.path.remove(str(sources))
        grammar.save(str(sources / "vard" / grammar.TABLE))
