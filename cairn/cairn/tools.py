"""The four things Cairn can do to a computer, and the questions it asks first.

Everything here is deliberately small and boring. The interesting part of an
agent is not the tool that writes a file; it is what happens when the model is
wrong, and the answer to that is a diff on the screen and a question with a
default of No.
"""

import difflib
import os
import pathlib
import shlex
import subprocess

MAX_OUTPUT = 20000


class Finished(Exception):
    """The model said it is done. Not an error: the end of the run."""

    def __init__(self, summary):
        super().__init__(summary)
        self.summary = summary


def truncate(text):
    if text is None:
        return ""
    if len(text) <= MAX_OUTPUT:
        return text
    half = MAX_OUTPUT // 2
    return (text[:half] + "\n... [cut] ...\n" + text[-half:])


class Tools:
    """The tools, bound to a folder and a way of asking the person."""

    def __init__(self, root, ask, auto_approve=False, timeout=120):
        self.root = pathlib.Path(root).resolve()
        self.ask = ask
        self.auto_approve = auto_approve
        self.timeout = timeout

    # ------------------------------------------------------------------ paths

    def _path(self, name, for_writing=False):
        """A path inside the folder we were started in.

        Absolute paths and `..` are refused rather than rewritten: an agent that
        silently means something else than it said is worse than one that says
        no, and the person can always start it in the folder they meant.
        """
        if not isinstance(name, str) or not name.strip():
            raise ValueError("no path given")
        # A model that sends " hello.txt", with a space in front, means
        # hello.txt. Left alone the space becomes part of the name, and a folder
        # appears called " Cairn-test" - which is what happened the first time a
        # small model was asked to make one.
        candidate = pathlib.Path(name.strip())
        if candidate.is_absolute():
            # An absolute path that points inside this folder means exactly what
            # it says, and models send them: "/home/aliaz/downloads", asked for
            # the Downloads folder in the home folder, was refused for being
            # absolute even though it was in the right place all along.
            inside = candidate.resolve()
            if inside != self.root and self.root not in inside.parents:
                raise ValueError(
                    f"{name} is outside {self.root}; give a path inside it, "
                    f"like {self._nearest(name)}")
            candidate = inside.relative_to(self.root)
        resolved = (self.root / candidate).resolve()
        if self.root != resolved and self.root not in resolved.parents:
            raise ValueError(f"{name} is outside {self.root}")
        if for_writing and resolved.is_dir():
            raise ValueError(f"{name} is a folder")
        if not resolved.exists():
            hint = self._did_you_mean(resolved)
            if hint:
                raise ValueError(f"there is no {self._show(resolved)}; {hint}")
        return resolved

    def _did_you_mean(self, resolved):
        """The name that exists, when only the capitalisation is wrong.

        Linux is exact about names, and a model is not: "downloads" for
        "Downloads" is a failure nobody learns anything from.
        """
        parent, wanted = resolved.parent, resolved.name
        try:
            names = [entry.name for entry in parent.iterdir()]
        except OSError:
            return None
        for name in names:
            if name.lower() == wanted.lower():
                return f"did you mean {self._show(parent / name)}?"
        return None

    def _nearest(self, name):
        """Something inside the folder to use as an example."""
        try:
            names = sorted(entry.name for entry in self.root.iterdir())
        except OSError:
            names = []
        return names[0] if names else "."

    def _show(self, path):
        try:
            return str(path.relative_to(self.root))
        except ValueError:
            return str(path)

    # ------------------------------------------------------------------ tools

    def list_dir(self, path="."):
        """Names, sizes and kinds in one folder - enough to choose what to read."""
        target = self._path(path)
        if not target.exists():
            return f"there is no {self._show(target)}"
        if target.is_file():
            return f"{self._show(target)} is a file, {target.stat().st_size} bytes"
        rows = []
        for entry in sorted(target.iterdir(), key=lambda p: (p.is_file(), p.name)):
            try:
                size = entry.stat().st_size
            except OSError:
                size = 0
            kind = "dir " if entry.is_dir() else "file"
            rows.append(f"{kind} {size:>9} {self._show(entry)}")
        if not rows:
            return f"{self._show(target)} is empty"
        return truncate("\n".join(rows))

    def read_file(self, path, start=None, lines=None):
        """A file, numbered, so the model can name what it wants to change."""
        target = self._path(path)
        if not target.exists() or target.is_dir():
            return f"there is no file {self._show(target)}"
        try:
            text = target.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            return f"could not read {self._show(target)}: {exc}"
        all_lines = text.splitlines()
        first = 1 if start is None else max(1, int(start))
        last = len(all_lines) if lines is None else min(len(all_lines), first + int(lines) - 1)
        body = "\n".join(f"{number:>5}  {all_lines[number - 1]}"
                         for number in range(first, last + 1))
        header = f"{self._show(target)}: {len(all_lines)} lines, showing {first}-{last}\n"
        return truncate(header + body)

    def write_file(self, path, content):
        """Writes a file, after showing exactly what would change.

        A file that exists is shown as a diff; a new one as the lines it would
        contain. Either way the answer to the question is No unless the person
        says otherwise.
        """
        target = self._path(path, for_writing=True)
        if not isinstance(content, str):
            raise ValueError("content must be text")
        old = ""
        if target.exists():
            try:
                old = target.read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                return f"could not read {self._show(target)}: {exc}"
        if old == content:
            return f"{self._show(target)} already says that; nothing written"
        if old:
            diff = list(difflib.unified_diff(
                old.splitlines(), content.splitlines(),
                fromfile=self._show(target), tofile=self._show(target), lineterm=""))
            change = "\n".join(diff)
        else:
            change = "\n".join("+" + line for line in content.splitlines())
        added = change.count("\n+") + (1 if change.startswith("+") else 0)
        question = (f"write {self._show(target)} "
                    f"({len(content.splitlines())} lines, {added} added)\n{truncate(change)}\n"
                    f"Write this?")
        if not self.auto_approve and not self.ask(question):
            return f"the person refused the change to {self._show(target)}"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return f"wrote {self._show(target)} ({len(content.splitlines())} lines)"

    # Commands that destroy things it is not possible to have meant in a folder
    # somebody is working in. Refused before the person is even asked, because
    # an approval prompt invites a reflex yes.
    NEVER = (
        "rm -rf /", "rm -fr /", "rm -rf /*", "rm -rf ~", "rm -rf ~/",
        "mkfs", "dd if=", "> /dev/sd", ":(){", "chmod -R 777 /",
    )

    def run_command(self, command, timeout=None):
        """Runs one shell command in the folder, and gives back what it said."""
        if not isinstance(command, str) or not command.strip():
            raise ValueError("no command given")
        squeezed = " ".join(command.split())
        for pattern in self.NEVER:
            if pattern in squeezed:
                raise ValueError(
                    f"{command!r} would destroy the machine, not the folder; "
                    "I will not run it")
        if not self.auto_approve and not self.ask(f"run: {command}"):
            return f"the person refused to run: {command}"
        limit = self.timeout if timeout is None else max(1, min(int(timeout), 3600))
        try:
            done = subprocess.run(
                command, shell=True, cwd=str(self.root), capture_output=True,
                text=True, timeout=limit,
                env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
        except subprocess.TimeoutExpired:
            return f"{command!r} was still running after {limit} seconds and was stopped"
        except OSError as exc:
            return f"could not run {command!r}: {exc}"
        parts = [f"exit status {done.returncode}"]
        if done.stdout:
            parts.append("stdout:\n" + done.stdout.rstrip())
        if done.stderr:
            parts.append("stderr:\n" + done.stderr.rstrip())
        return truncate("\n".join(parts))

    # ---------------------------------------------------------------- dispatch

    def call(self, name, arguments):
        """One tool call from the model, answered as text."""
        args = arguments if isinstance(arguments, dict) else {}
        if name == "finish":
            raise Finished(str(args.get("summary", "done")))
        try:
            if name == "list":
                return self.list_dir(args.get("path", "."))
            if name == "read":
                return self.read_file(args.get("path", ""), args.get("start"), args.get("lines"))
            if name == "write":
                return self.write_file(args.get("path", ""), args.get("content", ""))
            if name == "run":
                return self.run_command(args.get("command", ""), args.get("timeout"))
        except ValueError as exc:
            return f"refused: {exc}"
        return f"there is no tool called {name!r}; use list, read, write, run or finish"


def quote(command):
    """For anything that echoes a command back at a person."""
    try:
        return " ".join(shlex.quote(word) for word in shlex.split(command))
    except ValueError:
        return command
