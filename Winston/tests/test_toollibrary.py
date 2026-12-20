"""The tool library matches the real code, the worker's approved jobs and docs/TOOLS.md."""
import importlib
import inspect
import json
import os
import re
import sys
import tempfile
from pathlib import Path

os.environ["WINSTON_HOME"] = tempfile.mkdtemp(prefix="winston-library-")
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "Winston"), str(ROOT / "core")]

from winston import worker  # noqa: E402
from winston.jobs import documents  # noqa: E402
from winston_core import toollibrary as lib  # noqa: E402

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f" — {detail}" if detail else ""), flush=True)


def refused(call):
    try:
        call()
    except lib.ToolError as e:
        return str(e)
    return ""


def resolve(code):
    module, _, path = code.partition(":")
    target = importlib.import_module(module)
    for part in path.split("."):
        target = getattr(target, part)
    return target


def wrong_code(tool):
    """Why a built tool's entry does not match its code, or nothing."""
    try:
        target = resolve(tool.code)
    except (ImportError, AttributeError) as e:
        return f"{tool.name}: {e}"
    if tool.status == "offline" and tool.name != "draft_revise":      # revise takes the changes as keywords
        extra = set(tool.inputs) - set(inspect.signature(target).parameters)
        if extra:
            return f"{tool.name}: no such input {sorted(extra)}"
    return None


names = [t.name for t in lib.TOOLS]
check("every name is used once", len(names) == len(set(names)))
check("every label is a known one", all(
    t.status in lib.STATUSES and t.access in lib.ACCESS and t.approval in lib.APPROVAL and t.runs_on in ("PC", "Pi", "either")
    and all(i.kind in lib.TYPES for i in t.inputs.values()) for t in lib.TOOLS))
live = {t.name: resolve(t.code) for t in lib.TOOLS if t.status == "live"}
check("live tools are exactly the worker's approved jobs", live == worker.JOB_KINDS, ", ".join(sorted(live)))
problems = [p for t in lib.TOOLS if t.status in ("live", "offline") if (p := wrong_code(t))]
check("every built tool points at real code with those inputs", not problems, "; ".join(problems))
missing = [t.name for t in lib.TOOLS if t.status == "proposed" and not (ROOT / t.code).is_file()]
check("every proposed tool has its draft script", not missing, ", ".join(missing))
check("ideas claim no code", all(not t.code for t in lib.TOOLS if t.status == "idea"))
check("anything that changes things or contacts people needs approval",
      all(t.approval != "none" for t in lib.TOOLS if t.access in ("change", "contact")))
page = ROOT / "docs" / "TOOLS.md"
check("docs/TOOLS.md is up to date", page.is_file() and page.read_text(encoding="utf-8") == lib.as_markdown())

offered = lib.offer(["doc_search", "task_add"])
check("the AI is offered only the enabled tools", [o["name"] for o in offered] == ["doc_search", "task_add"]
      and offered[0]["parameters"]["required"] == ["description"] and lib.offer([]) == [])
check("a tool that is not built cannot be enabled", refused(lambda: lib.offer(["lookup"])))
check("the AI can never be given approval", refused(lambda: lib.offer(["draft_approve"])))
good = {"description": "council bills", "limit": 5}
check("correct inputs pass, and the worker reads the same names", lib.check_inputs("doc_search", good) == good
      and all(f'"{k}"' in inspect.getsource(documents.run_search) for k in lib.get("doc_search").inputs))
check("missing, unknown, empty and wrongly typed inputs are refused", all(refused(lambda v=v: lib.check_inputs("doc_search", v))
      for v in ({}, good | {"command": "x"}, {"description": " "}, good | {"limit": "5"}, good | {"limit": True}, ["x"])))


# The names the AI is told must be names the job reads, or the call fails however good the model is.
def module_source(code):
    return inspect.getsource(importlib.import_module(code.partition(":")[0]))


unread = [f"{t.name}.{k}" for t in lib.TOOLS if t.status == "live" for k in t.inputs if f'"{k}"' not in module_source(t.code)]
check("every live tool's inputs are names its job reads", not unread, ", ".join(unread))
watch = {"question": "What is he clicking?"}
check("fractional seconds pass and out-of-range numbers are refused",
      lib.check_inputs("screen_watch", watch | {"interval": 0.5}) == watch | {"interval": 0.5}
      and all(refused(lambda v=v: lib.check_inputs("screen_watch", watch | v))
              for v in ({"interval": 9}, {"interval": True}, {"duration": 0}, {"duration": 2.5})))
props = {o["name"]: o["parameters"]["properties"] for o in lib.offer(["file_edit_copy", "screen_open_file", "screen_watch"])}
check("the AI is told list shapes and number ranges",
      props["file_edit_copy"]["changes"]["items"].get("anyOf")
      and props["screen_open_file"]["screen"] == {"type": "integer", "description": props["screen_open_file"]["screen"]["description"],
                                                  "minimum": 1, "maximum": 16}
      and props["screen_watch"]["interval"]["type"] == "number")
base = {"ref": "work:a.xlsx", "name": "copy.xlsx"}
check("edit entries must have the fields the edit code reads",
      lib.check_inputs("file_edit_copy", base | {"changes": [{"sheet": "S", "cell": "B2", "expect": 1, "value": 2}]})
      and lib.check_inputs("file_edit_copy", base | {"changes": [{"find": "14th", "replace": "15th"}]})
      and all(refused(lambda c=c: lib.check_inputs("file_edit_copy", base | {"changes": [c]}))
              for c in ({"sheet": "S", "cell": "B2", "expected": 1, "value": 2}, ["14th", "15th"], {"find": "x"})))
similar = ("doc_search", "filepath_search", "doc_retrieve", "screen_observe", "screen_watch", "screen_describe_latest")
check("look-alike tools tell the AI when to choose each", all(lib.get(n).pick and lib.get(n).pick in o["description"]
                                                              for n, o in zip(similar, lib.offer(similar))))
asks = [o for o in lib.offer(["screen_open_file", "doc_search"]) if "asks him before it runs" in o["description"]]
check("the AI is told which tools ask first", [o["name"] for o in asks] == ["screen_open_file"])

# Welcome's copy of the library, and the switches Craige sees.
welcome = ROOT / "desk" / "Welcome UI"
rows = ",\n".join(f"  {json.dumps(t.name)}: {json.dumps({'status': t.status, 'approval': t.approval})}" for t in lib.TOOLS)
expected = ("// Made by build_tools.py from core/winston_core/toollibrary.py. Don't edit it by hand.\n"
            f"const TOOL_LIST = {{\n{rows},\n}};\n")
check("Welcome's tools-list.js is up to date", (welcome / "tools-list.js").read_text(encoding="utf-8") == expected)
toolbox = (welcome / "toolbox.js").read_text(encoding="utf-8")
placed = [n for names in re.findall(r"(?:tools: |ALWAYS = |LEFT_OUT = )\[([^\]]*)\]", toolbox) for n in re.findall(r'"(\w+)"', names)]
unplaced = sorted(set(names) - set(placed))
check("every tool has a place in Welcome's toolbox, once", not unplaced and len(placed) == len(set(placed)),
      "missing " + ", ".join(unplaced) if unplaced else "")

print(f"RESULTS: {sum(RESULTS)}/{len(RESULTS)}")
sys.exit(0 if all(RESULTS) else 1)
