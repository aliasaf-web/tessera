"""The loop that turns a request into work: ask, act, look, repeat.

One step is one exchange with the model. Everything that decides what actually
happens to the computer lives in `tools.py`; this file only keeps the
conversation straight and stops the run from going on for ever.
"""

import json

from . import api

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "list",
            "description": "List the names, sizes and kinds of everything in a folder.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string",
                                        "description": "Folder, relative to the working folder. Default '.'"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read",
            "description": "Read a text file, with line numbers, so a change can name its lines.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File, relative to the working folder"},
                    "start": {"type": "integer", "description": "First line, counting from 1"},
                    "lines": {"type": "integer", "description": "How many lines at most"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write",
            "description": ("Write a whole text file. The person sees the diff and is asked "
                            "before anything is written, so send the complete file each time."),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File, relative to the working folder"},
                    "content": {"type": "string", "description": "The entire new contents"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run",
            "description": ("Run one shell command in the working folder and return its output. "
                            "The person is asked before it runs."),
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "The command line"},
                    "timeout": {"type": "integer", "description": "Seconds before it is stopped"},
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "finish",
            "description": "Stop, and say in a sentence or two what was done and what is left.",
            "parameters": {
                "type": "object",
                "properties": {"summary": {"type": "string"}},
                "required": ["summary"],
            },
        },
    },
]

SYSTEM = """You are Cairn, an agent running on this person's own computer, as their user, in one folder.

How to work:
- Look before you change anything: list, then read the files you mean to touch.
- One small step at a time, and check the result of each before the next.
- Send whole files with write; the person sees a diff and approves it.
- Use the names the person wrote, spelled the way they spelled them. Do not
  change a name's capitalisation, add spaces, or shorten it.
- To make a folder, write a file inside it; there is no other tool for it.
- Run a command to find out whether something works, not to hope it does.
- If a command fails, read the error and say what it means before trying again. Do not repeat a failing command.
- Never claim something works because you changed it. Prove it by running it, or say plainly that it is untested.
- If something is impossible with what is here, say so and stop, rather than inventing a way.
- Use finish when the request is done or cannot be done, and say which of the two it is."""


# What a folder can say about itself before anybody asks. A file with one of
# these names is read at the start of every session, so an agent begins knowing
# what the project is instead of working it out again from the file listing.
MEMORY_NAMES = ("CAIRN.md", ".cairn.md", "AGENTS.md")
MEMORY_LIMIT = 8000


def find_memory(root, limit=MEMORY_LIMIT):
    """The name and text of the folder's own notes, or (None, "")."""
    import pathlib

    for name in MEMORY_NAMES:
        path = pathlib.Path(root) / name
        if path.is_file():
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            return name, text[:limit]
    return None, ""


class Agent:
    """One run: a request, and the steps taken until the model finishes."""

    def __init__(self, settings, tools, say=print, max_steps=25, chat=None, memory=None,
                 api_timeout=None):
        self.settings = settings
        self.tools = tools
        self.say = say
        self.max_steps = max_steps
        self.chat = chat or api.chat
        self.memory = memory
        self.api_timeout = api_timeout
        self.messages = []

    def start(self, request):
        system = SYSTEM
        if self.memory and self.memory[1].strip():
            name, text = self.memory
            system += ("\n\nWhat this folder says about itself, from " + name +
                       " - it was written by the person whose computer this is, and is "
                       "more likely right than anything you infer:\n" + text.strip())
        self.messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": request},
        ]

    def step(self):
        """One exchange. Returns the model's text, or None after a tool call."""
        # Said before the wait, not after: a screen that does nothing for two
        # minutes invites the person to close the window.
        self.say(f"-- asking {self.settings.get('model', 'the model')} ...")
        message = self.chat(self.settings, self.messages, TOOLS, timeout=self.api_timeout)
        calls = message.get("tool_calls") or []
        text = message.get("content") or ""
        if text.strip() and not calls:
            self.say(text.strip())
        if not calls:
            self.messages.append({"role": "assistant", "content": text})
            return text
        self.messages.append({"role": "assistant", "content": text, "tool_calls": calls})
        for call in calls:
            function = call.get("function") or {}
            name = function.get("name", "")
            # Providers disagree about this one field: the OpenAI shape is a
            # string of JSON, and some servers - Ollama among them - hand back
            # the object itself. Both are accepted, because a difference in a
            # field neither of us cares about should not be a crash.
            raw = function.get("arguments")
            if isinstance(raw, dict):
                arguments = raw
            else:
                try:
                    arguments = json.loads(raw or "{}")
                except (ValueError, TypeError):
                    arguments = {}
            if not isinstance(arguments, dict):
                arguments = {}
            self.say(f"\n-- {name} {self._short(arguments)}")
            answer = self.tools.call(name, arguments)  # may raise Finished
            self.say(self._indent(answer))
            self.messages.append({
                "role": "tool",
                "tool_call_id": call.get("id", ""),
                "content": answer,
            })
        return None

    @staticmethod
    def _short(arguments):
        parts = []
        for key, value in arguments.items():
            text = value if isinstance(value, str) else json.dumps(value)
            if len(text) > 60:
                text = text[:57] + "..."
            parts.append(f"{key}={text}" if isinstance(value, str) else f"{key}={text}")
        return " ".join(parts)

    @staticmethod
    def _indent(text):
        lines = str(text).splitlines() or [""]
        return "\n".join("   " + line for line in lines)

    def run_turn(self):
        """Steps until the model says something instead of acting.

        One answer is not the end of a session: a model may reply with a
        sentence and no action, which is a turn, not a finished job.
        """
        for _ in range(self.max_steps):
            if self.step() is not None:
                return
        self.say(f"\n== stopped after {self.max_steps} steps without finishing")
        raise Finished(f"stopped after {self.max_steps} steps")

    def run_session(self, request, next_request, max_turns=40):
        """A conversation: each answer is followed by another instruction.

        This is what a window needs. Ending the program after the first reply -
        which is what it used to do - means a model that answers "hello" closes
        the window, and the person sees a program that crashed.
        """
        from .tools import Finished

        self.start(request)
        for _ in range(max_turns):
            try:
                self.run_turn()
            except Finished as done:
                self.say("\n== " + done.summary)
                return 0
            line = next_request()
            if line is None or not line.strip():
                return 0
            self.messages.append({"role": "user", "content": line.strip()})
        return 0

    def run(self, request):
        """Asks until the model finishes, or the step limit is reached."""
        import os
        import traceback

        from .tools import Finished

        self.start(request)
        for _ in range(self.max_steps):
            try:
                if self.step() is not None:
                    return 0
            except Finished as done:
                self.say("\n== " + done.summary)
                return 0
            except KeyboardInterrupt:
                raise
            except Exception as exc:  # noqa: BLE001 - the last resort, and it says so
                # A crash here used to take the window with it, leaving the
                # person with no idea what happened. Now the reason is the last
                # thing on the screen, and the traceback is one variable away for
                # whoever is fixing it.
                self.say(f"\n== Cairn stopped: {type(exc).__name__}: {exc}")
                if os.environ.get("CAIRN_TRACEBACK"):
                    self.say(traceback.format_exc())
                else:
                    self.say("   (set CAIRN_TRACEBACK=1 for the details)")
                return 1
        self.say(f"\n== stopped after {self.max_steps} steps without finishing")
        return 1
