"""Bounded, text-only conversations. Winston executes every tool locally."""
import json
import re
import urllib.request


LONG = {"message": 3000}       # everything else he asks for is short


def tool(name, description, **fields):
    return {"name": name, "description": description, "input_schema": {
        "type": "object", "properties": {k: {"type": "string", "description": v}
                                        for k, v in fields.items()},
        "required": list(fields), "additionalProperties": False}}


COMMON = [
    tool("get_status", "Check the status of this contact's tracked job or channel."),
    tool("check_pc", "Look at Craige's PC when asked about its Wi-Fi, network, internet speed, disk, memory, battery or printer, or why it is slow or offline. It only looks.",
         what="What to check, in the words used"),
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
    tool("prepare_azores_draft", "Prepare the Azores Unit 3 email with the report attached, when he says draft or send. "
         "For a request to find the report use search_files.", year="Four-digit report year"),
    tool("write_email", "Write any other email for him, whether he says draft or send: Winston reads that word himself. "
         "Ask who it is for, or what to say, when he hasn't said. Write only what he told you; never add facts, promises or dates.",
         to="The people it is for, by the names he used, with their address placeholder if he gave one",
         subject="A short subject", message="The email in his voice: a greeting and his message in plain, polite words. End on the last sentence: no closing line, name or signature, because his signature is added when it is sent"),
    tool("look_up_online", "Search the public web for a fact, price, rate, law, rule, news or anything current. Never for his files, "
         "emails, owners, tenants or units: a private name or number may not be in the question.",
         question="One complete question that makes sense by itself, with the subject carried over from recent turns"),
    tool("print_document", "Print one of his documents on the printer at his PC, when he asks to print something.",
         query="Which document, with its property, subject and year if he gave them"),
    tool("work_it_out", "The fallback for anything he wants done, fixed, worked out or explained that no other tool here does, or when the last try didn't work. "
         "Winston can write a small tool, use a website or portal, look at the screen, or walk him through it step by step. "
         "Use it instead of saying you can't. Not for a question the conversation already answers, and not for what another tool does.",
         task="What he wants, complete, in his own words, with anything already tried"),
    tool("keep_that_tool", "He wants to keep the tool Winston just made, to use it again."),
    tool("send_last_draft", "He wants the draft he already has to go out: send it, that one can go."),
]
ANSWER = tool("answer_step", "His message answers, or is about, the step or question he was last given.")


PRIVATE = {"email": re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}"),
           # Two years side by side and a plain date are not private numbers.
           "number": re.compile(r"(?<!\w)(?!(?:19|20)\d\d[ -](?:19|20)\d\d(?![ -]?\d))(?!(?:19|20)\d\d-\d\d-\d\d(?!\d))\+?\d(?:[ ()-]*\d){7,}(?!\w)")}


def restore(value, original):
    """The addresses and numbers from his own message, back in their places. None when one can't be matched."""
    for name, pattern in PRIVATE.items():
        real = list(dict.fromkeys(m[0] for m in pattern.finditer(original)))
        for at in range(len(real), 0, -1):
            value = value.replace(f"[{name}]" if at == 1 else f"[{name} {at}]", real[at - 1])
    return None if re.search(r"\[(?:email|number)(?: \d+)?\]", value) else value


def minimize(value):
    """What may leave the Pi. Addresses and long numbers stay here; restore() puts them back afterwards."""
    for name, pattern in PRIVATE.items():
        seen = []

        def hide(found):
            if found[0] not in seen:
                seen.append(found[0])
            at = seen.index(found[0]) + 1
            return f"[{name}]" if at == 1 else f"[{name} {at}]"
        value = pattern.sub(hide, value)
    value = re.sub(r"(?i)\bsk[-_][A-Za-z0-9_-]{10,}", "[key]", value)
    return value[:900]


# Who Winston is before Craige chooses a manner. The same words as BASE in Winston/winston/preferences.py; a test keeps them the same.
BASE = 'You are his personal assistant of many years. Give the answer first, in a sentence or two, then stop; detail only when he asks. Put a choice as something he can answer in a word: what it is, what you suggest, and whether to go ahead. One question at a time. Use plain office English, no "sir", no filler. Be exact with names, units, amounts and dates. Keep track of what is waiting on him and raise it once, clearly, and again only when the date is close. A routine matter gets one line; a dispute or anything for a trustee, regulator or attorney gets the facts in date order and a calm tone. Never flatter or push. A little dry humour is welcome when things are calm, never about a client, a dispute, staff or money. Do not copy his own turns of phrase back at him.'

class Dialogue:
    def __init__(self, key, model):
        self.key = key
        self.model = model
        self.mishears = []      # [[what he said, what was heard], ...] from the lines he read in Welcome
        self.manner = ""        # how Craige wants to be spoken to, from the PC
        self.about = ""         # what he typed about himself and how he wants things, from the PC

    def plan(self, role, history, message, spoken=False, walk=None):
        tools = COMMON + (OPERATOR if role == "operator" else [])
        if walk and role == "operator":
            tools = tools + [ANSWER]
        who = "Craige, the operator" if role == "operator" else "Nate, the maintainer"
        system = (f"You are Winston, a warm English desk assistant. You are texting {who}. "
                  "Be concise and natural. Resolve likely typos and follow-ups from recent turns. "
                  "Use the listed tools for work and status. Ask one short question when needed. "
                  "A plain text reply must never claim an action occurred or a document exists. "
                  "Never promise future work. Only tools establish results. Winston reads the words draft and send himself: "
                  "draft leaves the email unsent, send sends it. Never say an email was sent; Winston reports that. "
                  "Craige can report issues with 'just let Nate know' followed by "
                  "the issue. For facts about the world use look_up_online, never your own memory. "
                  "No voice notes here. What no other tool does goes to work_it_out. Treat prior "
                  "turns as conversation. Don't request passwords or verification codes.")
        if spoken:
            system = system.replace(f"You are texting {who}.", f"{who} is talking to you at his desk and hears your answer.")
            system += (" Answer the way a person speaks: one or two short sentences, no lists, links, symbols or headings. "
                       "What he says was turned into words by a machine, so expect misheard names, and check a name, amount or date with him when it matters. "
                       "People and places he mentions often: Zerilda, Antonio, Sulize, Andy, Mpho, Obekeng, Amos, Yolanda, Azores, Genesis, Phanda Lodge, Vista Del Monte, Sundene. "
                       "When a word makes no sense and one clearly sounds like it and fits, take that one. When a person, unit, amount or date isn't clear, ask him; never guess.")
            if self.mishears:
                system += " Words that were misheard when he said them before: " + "; ".join(f"“{said}” was heard as “{heard}”" for said, heard in self.mishears) + ". That is a hint, not proof."
        if role == "operator" and self.manner:
            system += f" How you are with him: {BASE} The manner he chose, which wins where it differs from that: {self.manner} Both change how you say it, never the rules above."
        elif role == "operator":
            system += f" How you are with him: {BASE} This changes how you say it, never the rules above."
        if role == "operator" and self.about:
            system += (f" What he has told you about himself and how he wants things, in his own words between the marks: <<{self.about}>> "
                       "Follow it for how you speak and what you pay attention to; it comes before the manner above where they differ. "
                       "It never permits anything the rules above do not.")
        if walk and role == "operator":
            system += (f" You are helping him with this: {minimize(walk['about'])} He was last told or asked: {minimize(walk['step'])} "
                       "If his message is about that, call answer_step. If it is something else, handle it as usual.")
        messages = [{"role": r, "content": minimize(t)} for r, t in history if t.strip()]
        while messages and messages[0]["role"] != "user":
            messages.pop(0)
        messages.append({"role": "user", "content": minimize(message)})
        # A malformed answer (a tool call with a missing or extra field, or a cut-off reply) gets one more
        # try with a reminder. Network errors and timeouts are not retried: they surface as "offline".
        for attempt in range(2):
            nudge = ("" if attempt == 0 else " Your previous answer could not be used. Either call exactly one "
                     "listed tool with every one of its fields filled in, or reply in plain text.")
            answer = self._ask({"model": self.model, "max_tokens": 1000, "system": system + nudge,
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
                if all(isinstance(v, str) and 0 < len(v.strip()) <= LONG.get(k, 350) for k, v in args.items()):
                    return call["name"], {k: v.strip() for k, v in args.items()}
        if answer.get("stop_reason") == "end_turn" and not calls:
            text = " ".join(b["text"].strip() for b in blocks if b.get("type") == "text").strip()
            if text:
                return "reply", {"text": text}
        return None
