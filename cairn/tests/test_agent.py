"""What the loop does, with the model replaced by a script.

The model is the one part that cannot be tested from here - it is somebody
else's computer, and it answers differently every day. Everything else can be:
the order of the steps, whether a refusal blocks the change, whether a path
outside the folder is refused, and whether the run stops when the model says it
is done. A fake provider makes those answers exact.
"""

import json
import os
import pathlib
import shutil
import sys
import tempfile
import unittest
import unittest.mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from cairn import api, loop  # noqa: E402
from cairn.tools import Tools  # noqa: E402


def call(name, **arguments):
    return {"id": f"call-{name}", "type": "function",
            "function": {"name": name, "arguments": json.dumps(arguments)}}


class FakeProvider:
    """Answers with a script of messages, in order, and records what it was sent."""

    def __init__(self, messages):
        self.script = list(messages)
        self.seen = []

    def __call__(self, settings, messages, tools, timeout=180, opener=None):
        self.seen.append([dict(m) for m in messages])
        if not self.script:
            raise AssertionError("the loop asked more often than the script allows")
        return self.script.pop(0)


class AnAgentInAFolder(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="cairn-test-")
        self.root = pathlib.Path(self.folder)
        self.said = []
        self.refusals = []

    def tools(self, approve=True, auto=False):
        def ask(question):
            self.refusals.append(question)
            return approve
        return Tools(self.root, ask=ask, auto_approve=auto)

    def agent(self, script, tools=None, **kwargs):
        provider = FakeProvider(script)
        built = loop.Agent({"model": "fake", "base_url": "http://localhost", "api_key": "k"},
                           tools or self.tools(), say=self.said.append,
                           chat=provider, **kwargs)
        return built, provider

    # ---------------------------------------------------------------- reading

    def test_it_reads_before_it_writes_and_stops_when_told(self):
        (self.root / "hello.txt").write_text("one\ntwo\n", encoding="utf-8")
        script = [
            {"content": "", "tool_calls": [call("read", path="hello.txt")]},
            {"content": "",
             "tool_calls": [call("write", path="hello.txt", content="one\ntwo\nthree\n")]},
            {"content": "", "tool_calls": [call("finish", summary="added a line")]},
        ]
        agent, provider = self.agent(script)
        self.assertEqual(agent.run("add a line"), 0)
        self.assertEqual((self.root / "hello.txt").read_text(encoding="utf-8"), "one\ntwo\nthree\n")
        # The model was shown what it read: the tool's answer came back as a tool
        # message, which is the only way it can know the file's contents.
        last = provider.seen[-1]
        tool_lines = [m for m in last if m.get("role") == "tool"]
        self.assertTrue(any("one" in m.get("content", "") for m in tool_lines))
        # And the request itself was the first thing it was given.
        self.assertEqual(provider.seen[0][-1]["content"], "add a line")
        self.assertIn("added a line", self.said[-1])

    def test_the_person_is_shown_the_change_and_asked(self):
        (self.root / "notes.md").write_text("old\n", encoding="utf-8")
        script = [{"content": "", "tool_calls": [call("write", path="notes.md", content="new\n")]},
                  {"content": "", "tool_calls": [call("finish", summary="done")]}]
        agent, _ = self.agent(script)
        agent.run("change it")
        question = self.refusals[0]
        self.assertIn("-old", question.replace(" ", ""))
        self.assertIn("+new", question.replace(" ", ""))

    # --------------------------------------------------------------- refusing

    def test_a_refusal_means_nothing_happens(self):
        (self.root / "keep.txt").write_text("keep me\n", encoding="utf-8")
        script = [{"content": "", "tool_calls": [call("write", path="keep.txt", content="gone")]},
                  {"content": "", "tool_calls": [call("run", command="echo ran > marker")]},
                  {"content": "", "tool_calls": [call("finish", summary="refused")]}]
        agent, _ = self.agent(script, tools=self.tools(approve=False))
        agent.run("change things")
        self.assertEqual((self.root / "keep.txt").read_text(encoding="utf-8"), "keep me\n")
        self.assertFalse((self.root / "marker").exists())

    def test_it_refuses_to_reach_outside_the_folder(self):
        tools = self.tools(auto=True)
        for name in ("../../etc/passwd", "/etc/passwd"):
            answer = tools.call("write", {"path": name, "content": "x"})
            self.assertTrue(answer.startswith("refused:"), answer)
        self.assertFalse(pathlib.Path("/etc/passwd").read_text(encoding="utf-8").startswith("x"))

    # ---------------------------------------------------------------- running

    def test_a_command_runs_in_the_folder_and_says_what_it_returned(self):
        tools = self.tools(auto=True)
        answer = tools.call("run", {"command": "pwd"})
        self.assertIn("exit status 0", answer)
        self.assertIn(str(self.root.resolve()), answer)

    def test_a_failing_command_is_reported_not_hidden(self):
        tools = self.tools(auto=True)
        answer = tools.call("run", {"command": "exit 3"})
        self.assertIn("exit status 3", answer)

    def test_endless_output_is_cut_in_the_middle(self):
        tools = self.tools(auto=True)
        answer = tools.call("run", {"command": "yes a | head -n 20000"})
        self.assertLess(len(answer), 21000)
        self.assertIn("[cut]", answer)

    # ------------------------------------------------------------------ edges

    def test_an_unknown_tool_is_answered_rather_than_crashing(self):
        tools = self.tools(auto=True)
        self.assertIn("no tool called", tools.call("teleport", {}))

    def test_the_step_limit_stops_a_model_that_never_finishes(self):
        script = [{"content": "", "tool_calls": [call("list", path=".")]} for _ in range(5)]
        agent, _ = self.agent(script, max_steps=3)
        self.assertEqual(agent.run("do something"), 1)
        self.assertIn("stopped after 3 steps", self.said[-1])

    def test_finish_is_the_end_and_not_an_error(self):
        done = {"content": "",
                "tool_calls": [call("finish", summary="nothing to do")]}
        agent, _ = self.agent([done])
        self.assertEqual(agent.run("look"), 0)
        self.assertIn("nothing to do", self.said[-1])


class ATalkingModel(unittest.TestCase):
    """The answers around the model: a missing key, a refusal, a wrong shape."""

    def settings(self, **over):
        base = {"base_url": "http://localhost:1", "model": "m", "api_key": "k"}
        base.update(over)
        return base

    def test_no_key_says_so_instead_of_failing_obscurely(self):
        with self.assertRaises(api.ApiError) as caught:
            api.chat(self.settings(api_key=""), [], [])
        self.assertIn("cairn setup", str(caught.exception))

    def test_an_answer_of_the_wrong_shape_is_explained(self):
        class Answer:
            def __enter__(self):
                return self
            def __exit__(self, *exc):
                return False
            def read(self):
                return b'{"unexpected": true}'
        def opener(request, timeout=None):
            return Answer()
        with self.assertRaises(api.ApiError) as caught:
            api.chat(self.settings(), [], [], opener=opener)
        self.assertIn("not the shape expected", str(caught.exception))


if __name__ == "__main__":
    unittest.main()


class OverTheRealSocket(unittest.TestCase):
    """One exchange through an actual HTTP server, not a stand-in.

    Everything else here replaces `chat()`. This one replaces nothing but the
    provider: a tiny server on a random port speaks the OpenAI shape back, so
    the request that goes out - the address, the header, the body - is checked
    as bytes rather than assumed.
    """

    def test_the_request_and_the_answer_are_the_openai_shape(self):
        import http.server
        import threading

        seen = {}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", 0))
                seen["path"] = self.path
                seen["auth"] = self.headers.get("Authorization")
                seen["body"] = json.loads(self.rfile.read(length))
                answer = {"choices": [{"message": {"role": "assistant", "content": "ready"}}]}
                body = json.dumps(answer).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            settings = {"base_url": f"http://127.0.0.1:{server.server_port}/v1",
                        "model": "test-model", "api_key": "secret"}
            message = api.chat(settings, [{"role": "user", "content": "hi"}], tools=[])
        finally:
            server.shutdown()
            server.server_close()

        self.assertEqual(message["content"], "ready")
        self.assertEqual(seen["path"], "/v1/chat/completions")
        self.assertEqual(seen["auth"], "Bearer secret")
        self.assertEqual(seen["body"]["model"], "test-model")
        self.assertEqual(seen["body"]["messages"], [{"role": "user", "content": "hi"}])
        self.assertEqual(seen["body"]["temperature"], 0)


class OpeningFromTheMenu(unittest.TestCase):
    """The button in the menu has to open something.

    A desktop entry with Terminal=true asks the desktop for a terminal. When the
    launcher does not honour that, Cairn starts with nowhere to draw, exits, and
    the failure reads as "could not open" - which is what happened on the first
    machine it was installed on. So the check here is that the entry does not ask
    the desktop for a terminal at all, and that the program it runs looks for one
    itself and says so when there is none.
    """

    def setUp(self):
        self.root = pathlib.Path(__file__).resolve().parents[1]

    def test_the_menu_entry_does_not_ask_the_desktop_for_a_terminal(self):
        desktop = (self.root / "packaging" / "cairn.desktop").read_text(encoding="utf-8")
        self.assertIn("Exec=cairn-window", desktop)
        self.assertIn("Terminal=false", desktop)
        package = (self.root / "package.sh").read_text(encoding="utf-8")
        self.assertIn("usr/bin/cairn-window", package)

    def test_it_finds_a_terminal_and_says_so_when_it_cannot(self):
        import shutil
        import subprocess
        folder = tempfile.mkdtemp(prefix="cairn-path-")
        self.addCleanup(shutil.rmtree, folder, True)
        fake = pathlib.Path(folder) / "termia"
        calls = pathlib.Path(folder) / "calls"
        fake.write_text(f'#!/bin/sh\necho "$@" > {calls}\n', encoding="utf-8")
        fake.chmod(0o755)

        environment = {"PATH": folder, "HOME": folder}
        done = subprocess.run([str(self.root / "packaging" / "cairn-window")],
                              capture_output=True, text=True, env=environment, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(calls.read_text(encoding="utf-8").strip(), "-e /usr/bin/cairn-run")

        empty = pathlib.Path(folder) / "empty"
        empty.mkdir()
        done = subprocess.run([str(self.root / "packaging" / "cairn-window")],
                              capture_output=True, text=True,
                              env={"PATH": str(empty), "HOME": folder}, timeout=30)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("needs a terminal", done.stderr)


class AModelOnThisMachine(unittest.TestCase):
    """No account, no key: the model is a process on the same computer.

    What can be tested without one is the finding of it - that an address with
    nothing behind it produces instructions rather than a stack trace, and that
    a service which answers decides the model name, rather than the name being
    assumed and being wrong.
    """

    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="cairn-local-")
        self.addCleanup(shutil.rmtree, self.folder, True)
        patcher = unittest.mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": self.folder})
        patcher.start()
        self.addCleanup(patcher.stop)

    def serve(self, payload):
        import http.server
        import threading

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = json.dumps(payload).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}/v1"

    def test_with_no_service_it_gives_instructions_not_an_error(self):
        from cairn import __main__ as cli, config
        with unittest.mock.patch.object(
                config, "LOCAL", dict(config.LOCAL, base_url="http://127.0.0.1:9/v1")):
            self.assertEqual(cli.run_local(), 1)
            self.assertFalse(config.config_path().exists(), "a config was written anyway")

    def test_a_service_that_answers_decides_the_model(self):
        from cairn import __main__ as cli, config
        address = self.serve({"data": [{"id": "llama3.2:1b"}, {"id": "other"}]})
        with unittest.mock.patch.object(
                config, "LOCAL", dict(config.LOCAL, base_url=address)):
            # Each model is asked before it is chosen; here both answer.
            self.assertEqual(cli.run_local(try_model=lambda model: None), 0)
            saved = json.loads(config.config_path().read_text(encoding="utf-8"))
        self.assertEqual(saved["model"], "llama3.2:1b")
        self.assertEqual(saved["base_url"], address)
        self.assertTrue(config.is_local(saved["base_url"]))

    def test_this_machine_needs_no_key(self):
        from cairn import config
        self.assertTrue(config.is_local("http://127.0.0.1:11434/v1"))
        self.assertTrue(config.is_local("http://localhost:8080/v1"))
        self.assertFalse(config.is_local("https://api.openai.com/v1"))


class WhatTheLocalModelsSend(unittest.TestCase):
    """The shapes a server on this machine actually sends.

    Ollama returns `arguments` as an object where OpenAI returns a string of
    JSON. Reading only one of those is a crash on the first tool call, which is
    what happened the first time a local model was used - and it took the window
    with it, so there was no message to read.
    """

    def test_arguments_as_an_object_are_understood(self):
        folder = tempfile.mkdtemp(prefix="cairn-shape-")
        self.addCleanup(shutil.rmtree, folder, True)
        tools = Tools(pathlib.Path(folder), ask=lambda q: True, auto_approve=True)
        answer = tools.call("write", {"path": "a.txt", "content": "hello"})
        self.assertIn("wrote a.txt", answer)
        self.assertEqual((pathlib.Path(folder) / "a.txt").read_text(encoding="utf-8"), "hello")

    def test_a_crash_is_reported_and_not_thrown(self):
        said = []
        provider = FakeProvider([
            {"content": "", "tool_calls": [{"id": "1", "type": "function",
                                            "function": {"name": "list",
                                                         "arguments": "{not json"}}]},
        ])

        class Exploding:
            def call(self, name, arguments):
                raise RuntimeError("the model sent nonsense")

        agent = loop.Agent({"model": "m", "base_url": "u", "api_key": "k"},
                           Exploding(), say=said.append, chat=provider)
        self.assertEqual(agent.run("do it"), 1)
        self.assertIn("Cairn stopped: RuntimeError: the model sent nonsense", "\n".join(said))

    def test_bad_json_arguments_do_not_stop_the_run(self):
        folder = tempfile.mkdtemp(prefix="cairn-shape-")
        self.addCleanup(shutil.rmtree, folder, True)
        said = []
        provider = FakeProvider([
            {"content": "", "tool_calls": [{"id": "1", "type": "function",
                                            "function": {"name": "list",
                                                         "arguments": "{not json"}}]},
            {"content": "", "tool_calls": [call("finish", summary="gave up cleanly")]},
        ])
        agent = loop.Agent({"model": "m", "base_url": "u", "api_key": "k"},
                           Tools(pathlib.Path(folder), ask=lambda q: True, auto_approve=True),
                           say=said.append, chat=provider)
        self.assertEqual(agent.run("look"), 0)
        self.assertIn("gave up cleanly", said[-1])


class ASessionRatherThanAnAnswer(unittest.TestCase):
    """The window stays open between instructions.

    A model that answers with a sentence and no action used to end the program,
    so the window closed and the person saw a crash that was not one. "hello"
    was the whole of that bug.
    """

    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="cairn-session-")
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.said = []

    def test_a_reply_with_no_action_is_a_turn_not_the_end(self):
        script = [
            {"content": "hello", "tool_calls": []},
            {"content": "", "tool_calls": [call("list", path=".")]},
            {"content": "", "tool_calls": [call("finish", summary="looked")]},
        ]
        provider = FakeProvider(script)
        tools = Tools(pathlib.Path(self.folder), ask=lambda q: True, auto_approve=True)
        agent = loop.Agent({"model": "m", "base_url": "u", "api_key": "k"},
                           tools, say=self.said.append, chat=provider)
        asked = []

        def next_request():
            asked.append(True)
            return "now look around" if len(asked) == 1 else None

        self.assertEqual(agent.run_session("hi", next_request), 0)
        self.assertIn("hello", self.said)
        # The second instruction was given with the first answer still in context.
        last = provider.seen[-1]
        self.assertTrue(any(m.get("content") == "hello" for m in last))
        self.assertTrue(any(m.get("content") == "now look around" for m in last))
        self.assertIn("looked", "\\n".join(self.said))

    def test_an_empty_line_leaves(self):
        provider = FakeProvider([{"content": "done talking", "tool_calls": []}])
        tools = Tools(pathlib.Path(self.folder), ask=lambda q: True, auto_approve=True)
        agent = loop.Agent({"model": "m", "base_url": "u", "api_key": "k"},
                           tools, say=self.said.append, chat=provider)
        self.assertEqual(agent.run_session("hi", lambda: ""), 0)
        self.assertEqual(len(provider.script), 0)


class AFolderThatSaysWhatItIs(unittest.TestCase):
    """Memory is a file in the folder, read before the first instruction.

    Without it every session starts by working out from the file names what the
    project is - and a small model working that out is a small model guessing.
    """

    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="cairn-memory-")
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.root = pathlib.Path(self.folder)

    def agent(self, memory):
        provider = FakeProvider([{"content": "fine", "tool_calls": []}])
        built = loop.Agent({"model": "m", "base_url": "u", "api_key": "k"},
                           Tools(self.root, ask=lambda q: True, auto_approve=True),
                           say=lambda *_: None, chat=provider, memory=memory)
        return built, provider

    def test_the_notes_reach_the_model_before_it_is_asked_anything(self):
        if (self.root / "CAIRN.md").exists():
            name, text = loop.find_memory(self.root)
        else:
            name, text = None, ""
        self.assertIsNone(name)
        (self.root / "CAIRN.md").write_text("This folder is a test.\nUse tab indentation.\n",
                                            encoding="utf-8")
        name, text = loop.find_memory(self.root)
        self.assertEqual(name, "CAIRN.md")
        agent, provider = self.agent((name, text))
        agent.run("look around")
        system = provider.seen[0][0]
        self.assertEqual(system["role"], "system")
        self.assertIn("This folder is a test.", system["content"])
        self.assertIn("CAIRN.md", system["content"])

    def test_no_notes_means_no_guessing(self):
        agent, provider = self.agent(loop.find_memory(self.root))
        agent.run("look around")
        self.assertNotIn("says about itself", provider.seen[0][0]["content"])

    def test_agents_md_is_read_too(self):
        (self.root / "AGENTS.md").write_text("Rules live here.", encoding="utf-8")
        name, text = loop.find_memory(self.root)
        self.assertEqual(name, "AGENTS.md")
        self.assertIn("Rules live here.", text)

    def test_enormous_notes_are_cut(self):
        (self.root / "CAIRN.md").write_text("x" * 20000, encoding="utf-8")
        _, text = loop.find_memory(self.root)
        self.assertEqual(len(text), loop.MEMORY_LIMIT)


class NamesAreTakenAsWritten(unittest.TestCase):
    """A model that sends " hello.txt" means hello.txt.

    The first small model asked to make a folder made " Cairn-test", space and
    all, because the name was used exactly as it arrived. A leading or trailing
    space is not part of a name anybody means.
    """

    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="cairn-names-")
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.root = pathlib.Path(self.folder)
        self.tools = Tools(self.root, ask=lambda q: True, auto_approve=True)

    def test_a_space_around_a_name_is_not_part_of_it(self):
        answer = self.tools.call("write", {"path": "  notes.txt ", "content": "x"})
        self.assertIn("wrote notes.txt", answer)
        self.assertTrue((self.root / "notes.txt").exists())
        self.assertFalse((self.root / " notes.txt ").exists())

    def test_a_folder_is_made_by_writing_a_file_into_it(self):
        answer = self.tools.call("write", {"path": "cairn-test/inner.txt", "content": "hi"})
        self.assertIn("wrote cairn-test/inner.txt", answer)
        self.assertTrue((self.root / "cairn-test" / "inner.txt").is_file())


class TheBiggestModelPresent(unittest.TestCase):
    """After a second model is pulled, the bigger one is the one meant."""

    def test_the_largest_is_chosen(self):
        import re

        def size(name):
            found = re.search(r"(\d+(?:\.\d+)?)b", name.lower())
            return float(found.group(1)) if found else 0.0

        models = ["qwen2.5:0.5b", "qwen2.5:3b", "llama3.2:1b"]
        self.assertEqual(sorted(models, key=size, reverse=True)[0], "qwen2.5:3b")


class TheWordsPeopleType(unittest.TestCase):
    """`cairn local` has to mean what the instructions said it means.

    It was written as `--local`, and the word without dashes became a task: the
    model was asked to do "local" and answered that it could not help with that,
    which is a fine answer to a question nobody meant to ask.
    """

    def test_local_setup_and_doctor_work_as_words(self):
        from cairn import __main__ as cli
        with unittest.mock.patch.object(cli, "run_local", return_value=0) as local:
            self.assertEqual(cli.main(["local"]), 0)
            local.assert_called_once()
        with unittest.mock.patch.object(cli, "run_setup", return_value=0) as setup:
            self.assertEqual(cli.main(["setup"]), 0)
            setup.assert_called_once()
        with unittest.mock.patch.object(cli, "run_doctor", return_value=0) as doctor:
            self.assertEqual(cli.main(["doctor"]), 0)
            doctor.assert_called_once()

    def test_the_word_in_a_sentence_is_still_a_task(self):
        from cairn import __main__ as cli
        with unittest.mock.patch.object(cli, "run_local", return_value=0) as local:
            with unittest.mock.patch("builtins.input", return_value=""):
                cli.main(["check", "this", "local", "copy"])
            local.assert_not_called()


class WaitingForAnAnswer(unittest.TestCase):
    """A slow model must say so, and a failure must say why.

    The first run with a 3B model on a small laptop ended in 'timed out' with
    no explanation, after a screen that had shown nothing for three minutes.
    """

    def settings(self, **over):
        base = {"base_url": "http://localhost:1", "model": "m", "api_key": "k"}
        base.update(over)
        return base

    def test_the_request_asks_for_one_answer_not_a_stream(self):
        body = api.request_body(self.settings(), [{"role": "user", "content": "hi"}], [])
        self.assertIs(body["stream"], False)

    def test_a_wait_that_ends_says_how_long_and_what_to_do(self):
        import urllib.error
        def opener(request, timeout=None):
            raise urllib.error.URLError("timed out")
        with self.assertRaises(api.ApiError) as caught:
            api.chat(self.settings(timeout=90), [], [], opener=opener)
        message = str(caught.exception)
        self.assertIn("90 seconds", message)
        self.assertIn("smaller", message)

    def test_the_limit_comes_from_the_settings(self):
        seen = {}
        class Answer:
            def __enter__(self):
                return self
            def __exit__(self, *exc):
                return False
            def read(self):
                return b'{"choices":[{"message":{"content":"ok"}}]}'
        def opener(request, timeout=None):
            seen["timeout"] = timeout
            return Answer()
        api.chat(self.settings(timeout=123), [], [], opener=opener)
        self.assertEqual(seen["timeout"], 123)

    def test_the_wait_is_announced_before_it_happens(self):
        said = []
        provider = FakeProvider([{"content": "hi", "tool_calls": []}])
        agent = loop.Agent({"model": "qwen2.5:3b", "base_url": "u", "api_key": "k"},
                           Tools(tempfile.mkdtemp(), ask=lambda q: True, auto_approve=True),
                           say=said.append, chat=provider)
        agent.run("hello")
        self.assertIn("asking qwen2.5:3b", " ".join(said))


class UpdatingItself(unittest.TestCase):
    """The newest Cairn arrives without anybody typing a command.

    The address is fixed, so the same call works on every version, and installing
    stays apt's job - the program only fetches the package and hands it over.
    """

    def test_a_button_is_installed_for_it(self):
        root = pathlib.Path(__file__).resolve().parents[1]
        desktop = (root / "packaging" / "cairn-update.desktop").read_text(encoding="utf-8")
        self.assertIn("Exec=cairn-window update", desktop)
        self.assertIn("Terminal=false", desktop)
        package = (root / "package.sh").read_text(encoding="utf-8")
        self.assertIn("usr/share/applications/cairn-update.desktop", package)

    def test_the_address_never_changes(self):
        from cairn import __main__ as cli
        self.assertTrue(cli.LATEST.endswith("/cairn/cairn-latest.deb"))

    def test_it_refuses_something_too_small_to_be_a_package(self):
        import io
        from cairn import __main__ as cli
        class Tiny:
            def __enter__(self):
                return io.BytesIO(b"nope")
            def __exit__(self, *exc):
                return False
        with unittest.mock.patch("urllib.request.urlopen", return_value=Tiny()):
            self.assertEqual(cli.run_update(), 1)

    def test_dry_run_says_what_it_would_do_and_does_nothing(self):
        import io
        from cairn import __main__ as cli
        class Small:
            def __enter__(self):
                return io.BytesIO(b"x" * 4000)
            def __exit__(self, *exc):
                return False
        with unittest.mock.patch("urllib.request.urlopen", return_value=Small()):
            with unittest.mock.patch("subprocess.run") as run:
                self.assertEqual(cli.run_update(dry_run=True), 0)
                run.assert_not_called()


class SmallEnoughToBeQuick(unittest.TestCase):
    """Every answer begins by reading the instructions, on a slow processor.

    At 2820 characters the model was reading about 700 words before it could
    reply to 'hi'. That reading happens on the same one core as everything else,
    so the instructions are now about half the size, and there is a test that
    says so before they grow back.
    """

    def test_the_instructions_stay_short(self):
        import json
        from cairn import loop
        total = len(loop.SYSTEM) + len(json.dumps(loop.TOOLS))
        self.assertLess(total, 1800, f"{total} characters is too much to read per step")

    def test_the_wait_is_reported_in_seconds(self):
        said = []
        def slow(settings, messages, tools, timeout=None):
            return {"choices": [{"message": {"content": "hello", "tool_calls": []}}]}
        with unittest.mock.patch("time.monotonic", side_effect=[0.0, 61.0]):
            agent = loop.Agent({"model": "m"}, Tools(tempfile.mkdtemp(), ask=lambda q: True,
                                                     auto_approve=True), say=said.append, chat=slow)
            agent.run("hi")
        self.assertIn("answered in 61s", " ".join(said))


class AKeyThatIsCheckedBeforeItIsKept(unittest.TestCase):
    """Coming back to a hosted model, after a local one proved too slow.

    A key typed with one wrong character is a failure that appears later, wearing
    the costume of a broken agent. So the key is used once, in front of the
    person, and only kept if it answers.
    """

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="cairn-gemini-")
        self.addCleanup(shutil.rmtree, self.home, True)
        patch = unittest.mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": self.home})
        patch.start()
        self.addCleanup(patch.stop)

    def test_a_working_key_is_saved_and_the_address_is_googles(self):
        from cairn import __main__ as cli, config
        said = []
        answer = {"choices": [{"message": {"content": "ready", "tool_calls": []}}]}
        with unittest.mock.patch("cairn.api.chat", return_value=answer):
            self.assertEqual(cli.run_gemini(ask=lambda q: "good-key", say=said.append), 0)
        saved = config.load()
        self.assertEqual(saved["api_key"], "good-key")
        self.assertIn("generativelanguage.googleapis.com", saved["base_url"])
        self.assertTrue(any("It works" in line for line in said))

    def test_a_bad_key_is_refused_and_nothing_is_saved(self):
        from cairn import __main__ as cli, api, config
        said = []
        def refuse(*a, **k):
            raise api.ApiError("API key not valid")
        with unittest.mock.patch("cairn.api.chat", side_effect=refuse):
            self.assertEqual(cli.run_gemini(ask=lambda q: "typo", say=said.append), 1)
        self.assertFalse(config.config_path().exists())
        self.assertTrue(any("Nothing was saved" in line for line in said))

    def test_the_page_is_named(self):
        from cairn import __main__ as cli
        said = []
        with unittest.mock.patch("cairn.api.chat", side_effect=RuntimeError("no")):
            cli.run_gemini(ask=lambda q: "", say=said.append)
        self.assertIn("aistudio.google.com/apikey", " ".join(said))


class OnlyAModelThatAnswers(unittest.TestCase):
    """A model is chosen by asking it, not by reading its name.

    'cairn local' picked gpt-oss:20b-cloud because 20 is bigger than 3, and the
    cloud model answered 402 Payment Required - so the choice was made correctly
    and still left the person with a model that could not work.
    """

    def test_the_biggest_that_answers_is_the_one_used(self):
        from cairn import __main__ as cli
        said = {"gpt-oss:20b-cloud": "402 Payment Required", "qwen2.5:3b": None}
        chosen, problems = cli.working_model(list(said), lambda m: said[m])
        self.assertEqual(chosen, "qwen2.5:3b")
        self.assertEqual(problems, [("gpt-oss:20b-cloud", "402 Payment Required")])

    def test_nothing_answering_is_not_a_choice(self):
        from cairn import __main__ as cli
        chosen, problems = cli.working_model(["a:1b", "b:2b"], lambda m: "refused")
        self.assertIsNone(chosen)
        self.assertEqual(len(problems), 2)

    def test_sizes_are_read_from_names(self):
        from cairn import __main__ as cli
        self.assertEqual(cli.model_size("qwen2.5:0.5b"), 0.5)
        self.assertEqual(cli.model_size("gpt-oss:120b-cloud"), 120.0)
        self.assertEqual(cli.model_size("something-new"), 0.0)

    def test_local_refuses_and_saves_nothing_when_none_answer(self):
        from cairn import __main__ as cli, config
        home = tempfile.mkdtemp(prefix="cairn-local-")
        self.addCleanup(shutil.rmtree, home, True)
        with unittest.mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": home}):
            with unittest.mock.patch.object(cli, "probe_local", return_value=["a:1b"]):
                self.assertEqual(cli.run_local(try_model=lambda m: "402"), 1)
            self.assertFalse(config.config_path().exists())


class AnAddressThatIsAnAddress(unittest.TestCase):
    """The model's name in the address field, caught where it happens.

    A setup prompt answered in the wrong order saved "qwen2.5:1.5b" as the
    address, and the next job stopped with "unknown url type: qwen2.5" - a
    sentence that helps nobody.
    """

    def test_only_web_addresses_pass(self):
        from cairn import config
        self.assertTrue(config.looks_like_address("http://127.0.0.1:11434/v1"))
        self.assertTrue(config.looks_like_address("https://generativelanguage.googleapis.com/v1beta/openai"))
        self.assertFalse(config.looks_like_address("qwen2.5:1.5b"))
        self.assertFalse(config.looks_like_address(""))
        self.assertFalse(config.looks_like_address(None))

    def test_starting_with_a_bad_address_says_so_plainly(self):
        from cairn import __main__ as cli
        home = tempfile.mkdtemp(prefix="cairn-address-")
        self.addCleanup(shutil.rmtree, home, True)
        path = pathlib.Path(home) / "cairn"
        path.mkdir()
        (path / "config.json").write_text(
            json.dumps({"base_url": "qwen2.5:1.5b", "model": "x", "api_key": "local"}),
            encoding="utf-8")
        with unittest.mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": home}):
            self.assertEqual(cli.main([]), 1)


class FactsTheModelCannotGuess(unittest.TestCase):
    """The date, the folder, the disk - told, not asked about.

    'what day is it?' got 'I do not have access to real-time information' from a
    model running on the very machine that knew the answer.
    """

    def make(self):
        folder = tempfile.mkdtemp(prefix="cairn-facts-")
        self.addCleanup(shutil.rmtree, folder, True)
        return loop.Agent({"model": "m"}, Tools(folder, ask=lambda q: True, auto_approve=True),
                          say=lambda *a: None, chat=FakeProvider([]))

    def test_the_date_is_in_what_the_model_is_told(self):
        import datetime
        agent = self.make()
        agent.start("hi")
        system = agent.messages[0]["content"]
        self.assertIn(datetime.datetime.now().strftime("%A %d %B %Y"), system)

    def test_the_folder_and_the_disk_are_in_there_too(self):
        agent = self.make()
        agent.start("hi")
        system = agent.messages[0]["content"]
        self.assertIn(str(agent.tools.root), system)
        self.assertIn("GB of disk space free", system)

    def test_the_instructions_still_fit(self):
        import json
        agent = self.make()
        agent.start("hi")
        size = len(agent.messages[0]["content"]) + len(json.dumps(loop.TOOLS))
        self.assertLess(size, 2200, f"{size} characters per step is too much to read")


class NeverSaysItHasNoHands(unittest.TestCase):
    """A model with tools, told it has no tools, refuses the work.

    Asked the date and the free disk, the 1.5B model answered 'I'm sorry, but I
    can't access your computer' - with the date in its instructions and two tools
    it had not tried. It has to be told plainly that the hands are its own.
    """

    def test_the_instructions_say_the_hands_are_there(self):
        from cairn import loop
        self.assertIn("Never say you cannot access the computer", loop.SYSTEM)
        self.assertIn("use the tools", loop.SYSTEM)

    def test_it_is_still_short_enough_to_read(self):
        import json
        from cairn import loop
        size = len(loop.SYSTEM) + len(json.dumps(loop.TOOLS))
        self.assertLess(size, 1800, f"{size} characters is too much per step")


class TheHourAsWellAsTheDay(unittest.TestCase):
    """Told the day and asked the time, the model gave the day again.

    Facts are cheap; a missing one is not free. It cost a question, a twelve
    second wait, and an answer that was confidently wrong.
    """

    def test_the_clock_is_in_what_the_model_is_told(self):
        import datetime
        folder = tempfile.mkdtemp(prefix="cairn-clock-")
        self.addCleanup(shutil.rmtree, folder, True)
        agent = loop.Agent({"model": "m"}, Tools(folder, ask=lambda q: True, auto_approve=True),
                           say=lambda *a: None, chat=FakeProvider([]))
        agent.start("hi")
        system = agent.messages[0]["content"]
        self.assertIn("the time is", system)
        self.assertIn(datetime.datetime.now().astimezone().strftime("%H:%M"), system)


class WordsAsTheyAreWritten(unittest.TestCase):
    """A streamed answer, put back together into the message it makes.

    Twelve seconds of blank screen reads as a broken program; the same twelve
    seconds with words arriving reads as work. The message that comes out has to
    be identical either way, including the tool calls, which arrive in pieces.
    """

    def lines(self, *pieces):
        return [f"data: {json.dumps(piece)}" for piece in pieces] + ["data: [DONE]"]

    def test_pieces_arrive_and_are_joined(self):
        said = []
        pieces = self.lines(
            {"choices": [{"delta": {"content": "Hel"}}]},
            {"choices": [{"delta": {"content": "lo"}}]},
        )
        message = api.read_stream(iter(p.encode() for p in pieces), said.append)
        self.assertEqual(said, ["Hel", "lo"])
        self.assertEqual(message["content"], "Hello")
        self.assertNotIn("tool_calls", message)

    def test_a_tool_call_split_across_pieces_is_one_call(self):
        pieces = self.lines(
            {"choices": [{"delta": {"tool_calls": [
                {"index": 0, "function": {"name": "write", "arguments": '{"path":'}}]}}]},
            {"choices": [{"delta": {"tool_calls": [
                {"index": 0, "function": {"arguments": ' "a.txt"}'}}]}}]},
        )
        message = api.read_stream(iter(p.encode() for p in pieces), lambda t: None)
        self.assertEqual(len(message["tool_calls"]), 1)
        function = message["tool_calls"][0]["function"]
        self.assertEqual(function["name"], "write")
        self.assertEqual(json.loads(function["arguments"]), {"path": "a.txt"})

    def test_a_server_that_ignores_the_request_still_answers(self):
        body = json.dumps({"choices": [{"message": {"content": "whole", "tool_calls": []}}]})

        class Whole:
            def __enter__(self):
                return self
            def __exit__(self, *exc):
                return False
            def __iter__(self):
                return iter([body.encode()])
            def read(self):
                return body.encode()

        said = []
        message = api.chat({"base_url": "http://x", "model": "m", "api_key": "k"},
                           [], [], opener=lambda request, timeout=None: Whole(),
                           on_text=said.append)
        self.assertEqual(message["content"], "whole")
        self.assertEqual(said, [], "nothing was streamed, so nothing should be echoed")

    def test_the_agent_prints_what_it_is_given_as_it_comes(self):
        said = []
        def streaming(settings, messages, tools, timeout=None, on_text=None):
            for word in ("It ", "is ", "noon."):
                on_text(word)
            return {"content": "It is noon.", "tool_calls": []}
        tools = Tools(tempfile.mkdtemp(), ask=lambda q: True, auto_approve=True)
        agent = loop.Agent({"model": "m"}, tools, say=said.append, chat=streaming)
        agent.run("what time is it")
        self.assertIn("It ", said)
        self.assertIn("noon.", said)


class PathsThatMeanWhatTheySay(unittest.TestCase):
    """An absolute path inside the folder is inside the folder.

    Asked what was in the downloads folder, the model sent
    /home/aliaz/downloads - correct in every respect - and was refused for being
    absolute, then apologised to the person for something it had done right.
    """

    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="cairn-paths-")
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.root = pathlib.Path(self.folder)
        (self.root / "Downloads").mkdir()
        (self.root / "Downloads" / "one.pdf").write_text("x", encoding="utf-8")
        self.tools = Tools(self.root, ask=lambda q: True, auto_approve=True)

    def test_an_absolute_path_inside_the_folder_is_accepted(self):
        answer = self.tools.call("list", {"path": str(self.root / "Downloads")})
        self.assertIn("one.pdf", answer)

    def test_an_absolute_path_outside_is_still_refused_with_an_example(self):
        message = self.tools.call("list", {"path": "/etc"})
        self.assertIn("outside", message)
        self.assertIn("Downloads", message, "the example should be something that exists")

    def test_the_wrong_capitalisation_is_named(self):
        message = self.tools.call("list", {"path": "downloads"})
        self.assertIn("did you mean Downloads", message)

    def test_an_absolute_path_inside_can_be_written_to(self):
        target = str(self.root / "Downloads" / "two.txt")
        self.tools.call("write", {"path": target, "content": "y"})
        self.assertTrue((self.root / "Downloads" / "two.txt").is_file())


class SaidOnceNotTwice(unittest.TestCase):
    """Streamed words are the answer; repeating them at the end is a stutter.

    The first working listing of a folder ended with the same sentence twice on
    screen - once as it streamed, once when the step finished.
    """

    def test_a_streamed_answer_is_not_printed_again(self):
        said = []
        def streaming(settings, messages, tools, timeout=None, on_text=None):
            for word in ("One ", "file."):
                on_text(word)
            return {"content": "One file.", "tool_calls": []}
        tools = Tools(tempfile.mkdtemp(), ask=lambda q: True, auto_approve=True)
        agent = loop.Agent({"model": "m"}, tools, say=said.append, chat=streaming)
        agent.run("what is there")
        joined = "|".join(said)
        # The pieces, once each - and no whole sentence printed afterwards.
        self.assertEqual(joined.count("One "), 1, joined)
        self.assertEqual(joined.count("file."), 1, joined)
        self.assertNotIn("One file.", said, joined)

    def test_an_answer_that_was_not_streamed_is_printed_once(self):
        said = []
        provider = FakeProvider([{"content": "No tools needed.", "tool_calls": []}])
        agent = loop.Agent({"model": "m"}, Tools(tempfile.mkdtemp(), ask=lambda q: True,
                                                 auto_approve=True), say=said.append, chat=provider)
        agent.run("hello")
        self.assertEqual("|".join(said).count("No tools needed."), 1)


class DeletingIsPossibleAndRefusedOnlyWhenItShouldBe(unittest.TestCase):
    """There was no way to delete anything, so the model apologised.

    Asked to remove a file, it answered 'I'm sorry, but I can't assist with
    that' - truthfully, because it had no tool that removes anything. Deleting
    goes through run, where the command is shown and the person says yes.
    """

    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="cairn-delete-")
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.root = pathlib.Path(self.folder)
        (self.root / "old.deb").write_text("x", encoding="utf-8")

    def test_the_instructions_say_deleting_is_done_with_run(self):
        from cairn import loop
        self.assertIn("use run with rm or mv", loop.SYSTEM)

    def test_a_file_is_deleted_when_the_command_is_approved(self):
        tools = Tools(self.root, ask=lambda q: True, auto_approve=False)
        answer = tools.call("run", {"command": "rm old.deb"})
        self.assertIn("exit status 0", answer)
        self.assertFalse((self.root / "old.deb").exists())

    def test_a_file_is_kept_when_the_person_says_no(self):
        tools = Tools(self.root, ask=lambda q: False)
        answer = tools.call("run", {"command": "rm old.deb"})
        self.assertIn("refused", answer)
        self.assertTrue((self.root / "old.deb").exists())

    def test_wiping_the_machine_is_refused_before_anybody_is_asked(self):
        asked = []
        tools = Tools(self.root, ask=lambda q: asked.append(q) or True, auto_approve=False)
        answer = tools.call("run", {"command": "sudo rm -rf / --no-preserve-root"})
        self.assertIn("refused", answer)
        self.assertEqual(asked, [], "the person should not even be offered this")
