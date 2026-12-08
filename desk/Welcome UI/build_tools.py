"""Copies each tool's name, status and approval from the tool library into tools-list.js. It only reads the library.

    python "desk/Welcome UI/build_tools.py"

Run it after the library changes. It also lists tools that toolbox.js hasn't placed yet, or names that no longer exist.
"""
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE.parents[1] / "core"))

from winston_core import toollibrary  # noqa: E402

tools = toollibrary.TOOLS.values() if isinstance(toollibrary.TOOLS, dict) else toollibrary.TOOLS
listed = {t.name: {"status": t.status, "approval": t.approval} for t in tools}
rows = ",\n".join(f"  {json.dumps(name)}: {json.dumps(about)}" for name, about in listed.items())
(HERE / "tools-list.js").write_text(
    f"// Made by build_tools.py from core/winston_core/toollibrary.py. Don't edit it by hand.\nconst TOOL_LIST = {{\n{rows},\n}};\n",
    encoding="utf-8", newline="\n")

source = (HERE / "toolbox.js").read_text(encoding="utf-8")
lists = re.findall(r"(?:tools: |ALWAYS = |LEFT_OUT = )\[([^\]]*)\]", source)
placed = [name for names in lists for name in re.findall(r'"(\w+)"', names)]
print(f"{len(listed)} tools written to tools-list.js")
for title, names in (("Not placed in toolbox.js, so they stay off", set(listed) - set(placed)),
                     ("In toolbox.js but not in the library", set(placed) - set(listed)),
                     ("Placed more than once", {n for n in placed if placed.count(n) > 1})):
    if names:
        print(f"{title}: {', '.join(sorted(names))}")
