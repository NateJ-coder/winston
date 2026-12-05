"""Terminal entry point.

  python -m winston.docsearch roots add <name> <path>     register or repoint a folder
  python -m winston.docsearch roots list
  python -m winston.docsearch roots remove <name>
  python -m winston.docsearch search "<description>" [--folder NAME] [--within SUBFOLDER] [--max-reads N] [--json]
  python -m winston.docsearch retrieve "<ref>" [--json]
"""
import argparse
import json
import sys

from . import register_root, remove_root, retrieve, roots, search


def _print_search(r):
    print(f"Request : {r['query']}")
    if r.get("outcome") == "no_folders":
        print(r["message"])
        return
    u = r["understood"]
    bits = [f"{w} {n}" for w, n in u["qualified"]] + [str(y) for y in u["years"]] + u["names"] + u["status"]
    print(f"Understood: {', '.join(bits) or '-'} | topic: {' '.join(u['topics']) or '-'}"
          + (" | several files wanted" if u["multi"] else ""))
    for f in r["folders"]:
        if f.get("available"):
            print(f"Folder  : {f['name']} -> {f['path']}  [{f['windows_search']}; {f['documents']} documents, "
                  f"{f['read_now']} read now, {f['from_cache']} from cache"
                  + (f", {f['deferred']} deferred" if f.get("deferred") else "") + "]")
        else:
            print(f"Folder  : {f['name']} -> UNAVAILABLE")
    print(f"Outcome : {r['outcome'].upper()} — {r['message']}  ({r['elapsed_ms']} ms)")
    if r.get("coverage"):
        print(f"Coverage: {r['coverage']['summary']}")
    for i, c in enumerate(r["candidates"], 1):
        print(f"\n {i}. {c['path']}   (score {c['score']}, folder {c['folder']})")
        for e in c["evidence"]:
            print(f"      + {e}")
        for n in c["caveats"]:
            print(f"      ! {n}")
        if c["windows_search_also_matched"]:
            print("      · Windows Search full-text index also matched this file")
        print(f"      ref: {c['ref']}")
    if r.get("distinguish"):
        print("\n What would distinguish them:")
        for d in r["distinguish"]:
            print(f"   - {d}")
    if r.get("year_coverage"):
        print("\n Year coverage: " + "; ".join(f"{y}: {len(v)} file(s)" for y, v in r["year_coverage"].items()))
    if r["excluded"]:
        print("\n Ruled out:")
        for e in r["excluded"]:
            print(f"   x {e['path']} — {e['reason']}")
    if r["not_checked"]:
        print("\n Could not check:")
        for n in r["not_checked"]:
            print(f"   ? {n['path']} — {n['reason']}: {n['detail']}")
    for w in r["warnings"]:
        print(f" WARNING: {w}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m winston.docsearch", description="Winston local document search")
    sub = ap.add_subparsers(dest="cmd", required=True)
    ro = sub.add_parser("roots")
    ro.add_argument("action", choices=["add", "list", "remove"])
    ro.add_argument("name", nargs="?")
    ro.add_argument("path", nargs="?")
    se = sub.add_parser("search")
    se.add_argument("description")
    se.add_argument("--folder")
    se.add_argument("--within")
    se.add_argument("--limit", type=int, default=5)
    se.add_argument("--max-reads", type=int, default=None,
                    help="read at most N uncached documents now; the rest are reported as deferred (partial)")
    se.add_argument("--json", action="store_true")
    rt = sub.add_parser("retrieve")
    rt.add_argument("ref")
    rt.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    if a.cmd == "roots":
        if a.action == "add":
            if not (a.name and a.path):
                ap.error("roots add <name> <path>")
            r = register_root(a.name, a.path)
            print(f"Approved folder '{r['name']}' -> {r['path']}")
        elif a.action == "remove":
            remove_root(a.name)
            print(f"Removed '{a.name}' (files untouched)")
        else:
            for k, v in roots().items():
                print(f"{k:20} {v}")
        return 0
    if a.cmd == "search":
        r = search(a.description, a.folder, a.within, a.limit, max_reads=a.max_reads)
        if a.json:
            print(json.dumps(r, indent=1, ensure_ascii=False))
        else:
            _print_search(r)
        return 0 if r["outcome"] in ("match", "ambiguous") else 2
    if a.cmd == "retrieve":
        r = retrieve(a.ref)
        if a.json:
            print(json.dumps(r, indent=1, ensure_ascii=False))
        else:
            print(f"Status  : {r['status'].upper().replace('_', ' ')} — {r.get('message', '')}")
            if r.get("absolute_path"):
                print(f"File    : {r['absolute_path']}")
            if r.get("size") is not None:
                print(f"Size    : {r['size']} bytes   sha256 {r['sha256'][:16]}…")
        return 0 if r["status"] == "ok" else 3


if __name__ == "__main__":
    sys.exit(main())
