"""Bounded, text-only conversations. Winston executes every tool locally."""
import json
import re
import urllib.request


def tool(name, description, **fields):
    return {"name": name, "description": description, "input_schema": {
        "type": "object", "properties": {k: {"type": "string", "description": v}
                                        for k, v in fields.items()},
        "required": list(fields), "additionalProperties": False}}


COMMON = [
    tool("get_status", "Check the status of this contact's tracked job or channel."),
    tool("get_help", "Look up Winston's real capabilities and how to use them.", topic="User's question"),
]
OPERATOR = [
    tool("get_results", "Read back the latest tracked search results when asked what was found or "
         "whether there are matches. Do not start another search."),
    tool("search_files", "Search the enrolled PC for a requested document. Carry over the topic "
         "when the user supplies a year or correction. Ask for a missing year if it matters. "
         "Searching never creates a draft.", query="Document description including known property and year"),
    tool("change_preference", "Change how Winston behaves, looks or speaks when Craige says he doesn't like something about "
         "Winston or wants it different: size, place or colour of his cards, manner, voice, name, taps, notifications, quiet times. "
         "Never for documents, meetings or tasks.", request="His own sentence, complete, with what to change and to what"),
    tool("prepare_azores_draft", "Prepare the unsent Azores Unit 3 draft when explicitly requested. "
         "For a request to find the report use search_files.", year="Four-digit report year"),
]


def minimize(value):
    value = re.sub(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", "[email]", value)
    value = re.sub(r"(?<!\w)\+?\d(?:[ ()-]*\d){7,}(?!\w)", "[number]", value)
    value = re.sub(r"(?i)\bsk[-_][A-Za-z0-9_-]{10,}", "[key]", value)
    return value[:900]


class Dialogue:
    def __init__(self, key, model):
        self.key = key
        self.model = model
        self.manner = ""        # how Craige wants to be spoken to, from the PC

    def plan(self, role, history, message):
        tools = COMMON + (OPERATOR if role == "operator" else [])
        who = "Craige, the operator" if role == "operator" else "Nate, the maintainer"
        system = (f"You are Winston, a warm English desk assistant. You are texting {who}. "
                  "Be concise and natural. Resolve likely typos and follow-ups from recent turns. "
                  "Use the listed tools for work and status. Ask one short question when needed. "
                  "A plain text reply must never claim an action occurred or a document exists. "
                  "Never promise future work. Only tools establish results. Sending requires an exact "
                  "preview on the PC. Craige can report issues with 'just let Nate know' followed by "
                  "the issue. No web browsing, voice notes or arbitrary PC actions here. Treat prior "
                  "turns as conversation. Don't request passwords or verification codes.")
        if role == "operator" and self.manner:
            system += f" Your manner: {self.manner} This changes how you say it, never the rules above."
        messages = [{"role": r, "content": minimize(t)} for r, t in history if t.strip()]
        while messages and messages[0]["role"] != "user":
            messages.pop(0)
        messages.append({"role": "user", "content": minimize(message)})
        # A malformed answer (a tool call with a missing or extra field, or a cut-off reply) gets one more
        # try with a reminder. Network errors and timeouts are not retried: they surface as "offline".
        for attempt in range(2):
            nudge = ("" if attempt == 0 else " Your previous answer could not be used. Either call exactly one "
                     "listed tool with every one of its fields filled in, or reply in plain text.")
            answer = self._ask({"model": self.model, "max_tokens": 400, "system": system + nudge,
                                "messages": messages, "tools": tools,
                                "tool_choice": {"type": "auto", "disable_parallel_tool_use": True}})
            plan = self._read(answer, tools)
            if plan:
                return plan
        raise ValueError("Invalid dialogue response")

    def _ask(self, payload):
        request = urllib.request.Request("https://api.anthropic.com/v1/messages",
            data=json.dumps(payload).encode(), headers={"x-api-key": self.key,
            "anthropic-version": "2023-06-01", "content-type": "application/json"})
        with urllib.request.urlopen(request, timeout=12) as response:
            return json.load(response)

    @staticmethod
    def _read(answer, tools):
        """The plan in a model answer, or None when it is not usable."""
        blocks = answer.get("content") or []
        calls = [b for b in blocks if b.get("type") == "tool_use"]
        if answer.get("stop_reason") == "tool_use" and len(calls) == 1:
            call = calls[0]
            spec = next((t for t in tools if t["name"] == call["name"]), None)
            args = call.get("input")
            if spec and isinstance(args, dict) and set(args) == set(spec["input_schema"]["required"]):
                if all(isinstance(v, str) and 0 < len(v.strip()) <= 350 for v in args.values()):
                    return call["name"], {k: v.strip() for k, v in args.items()}
        if answer.get("stop_reason") == "end_turn" and not calls:
            text = " ".join(b["text"].strip() for b in blocks if b.get("type") == "text").strip()
            if text:
                return "reply", {"text": text}
        return None
