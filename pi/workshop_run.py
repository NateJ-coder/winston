"""One run of one small program, inside the sandbox. systemd starts this for each connection (winston-workshop@.service) and throws
everything away afterwards. There is no network, no key and none of Winston's files in here; what the program wants from outside it
has to ask for, and winston_workshop.py decides. So nothing in this file has to be trusted.
"""
import json
import resource
import sys
import traceback

CPU, MEMORY, FILE = 30, 400 << 20, 8 << 20


class Refused(Exception):
    pass


class Winston:
    """What a tool gets to work with."""

    def __init__(self, line_in, line_out):
        self._in, self._out = line_in, line_out

    def _ask(self, **what):
        self._out.write(json.dumps(what) + "\n")
        self._out.flush()
        line = self._in.readline()
        if not line:
            raise SystemExit(1)
        answer = json.loads(line)
        if "refused" in answer:
            raise Refused(answer["refused"])
        return answer["ok"]

    def fetch(self, url):
        """GET a public https address: {"status", "text"}."""
        return self._ask(ask="fetch", url=str(url))

    def pc(self, check):
        """A look at his PC: "network", "speed", "disk", "memory", "battery" or "printers"."""
        return self._ask(ask="pc", check=str(check))

    def mcp_tools(self, server):
        """What an MCP server offers: [{"name", "description", "inputs", "only_reads"}]."""
        return self._ask(ask="mcp_tools", server=str(server))

    def mcp(self, server, tool, **inputs):
        """Use one tool of an MCP server. Returns its text."""
        return self._ask(ask="mcp", server=str(server), tool=str(tool), inputs=inputs)


def main():
    for what, most in ((resource.RLIMIT_CPU, CPU), (resource.RLIMIT_AS, MEMORY), (resource.RLIMIT_FSIZE, FILE), (resource.RLIMIT_CORE, 0), (resource.RLIMIT_NOFILE, 64)):
        resource.setrlimit(what, (most, most))
    line_in, line_out = sys.stdin, sys.stdout
    job = json.loads(line_in.readline(400_000))
    sys.stdout = sys.stderr                       # print() in a tool goes nowhere
    space = {"__name__": "tool"}
    try:
        exec(compile(job["code"], "tool.py", "exec"), space)
        result = {"done": str(space["run"](job["inputs"], Winston(line_in, line_out)))[:20_000]}
    except Refused as no:
        result = {"refused": str(no)[:500]}
    except BaseException as error:                # the sandbox is the limit, not this
        result = {"error": "".join(traceback.format_exception(type(error), error, error.__traceback__, limit=-3))[-1500:]}
    line_out.write(json.dumps(result) + "\n")
    line_out.flush()


if __name__ == "__main__":
    main()
