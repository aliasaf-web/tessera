"""The command a person runs: `cairn`."""

import argparse
import os
import sys

from . import __version__, api, config, loop
from .tools import Tools


def ask_on_terminal(question):
    """Yes or no, with No as the answer to anything else.

    Every question this asks is about changing the computer, so the safe answer
    has to be the one that needs no thinking: press Enter and nothing happens.
    """
    print()
    print(question)
    try:
        answer = input("  [y/N] ")
    except (EOFError, KeyboardInterrupt):
        print()
        return False
    return answer.strip().lower() in ("y", "yes")


def run_setup(ask=input, say=print):
    """One question, then the rest is done for you.

    Three prompts in a row invited answers in the wrong order - the model's name
    went where the address belongs, twice - so the choice is now a list, and
    whatever is picked does the rest itself.
    """
    settings = config.load()
    here = probe_local(config.LOCAL["base_url"])
    say("How should Cairn think?\n")
    say("  1) a model on this machine - no account, no key, nothing leaves it")
    if here:
        say(f"     (found already: {', '.join(here[:4])})")
    else:
        say("     (nothing found yet; this explains how to install ollama)")
    say("  2) Google's model - a free key from aistudio.google.com")
    say("  3) something else - you type the address and the model's name")
    say("")
    try:
        answer = ask("Which one? [1] ").strip()
    except (EOFError, KeyboardInterrupt):
        say("")
        return 1
    if answer in ("", "1"):
        return run_local()
    if answer == "2":
        return run_gemini(ask=ask, say=say)
    if answer == "3":
        say("")
        for key, label in (("base_url", "Address"), ("model", "Model"), ("api_key", "API key")):
            shown = settings[key] if key != "api_key" else ("(kept)" if settings[key] else "")
            try:
                given = ask(f"{label} [{shown}]: ").strip()
            except (EOFError, KeyboardInterrupt):
                say("")
                return 1
            if given:
                settings[key] = given
        if not config.looks_like_address(settings.get("base_url", "")):
            say(f"That address is not one: {settings.get('base_url')!r}")
            say("It should start with http:// or https:// - nothing was saved.")
            return 1
        path = config.save(settings)
        say(f"\nSaved to {path}, readable only by you.")
        return 0
    say("That is not one of the choices; nothing was changed.")
    return 1


def probe_local(base_url, timeout=3):
    """The models an already-running local service offers, or None if none is.

    Asking rather than assuming: whichever model was pulled is the one to use,
    and an address that answers with a list is proof the service is there.
    """
    import json
    import urllib.error
    import urllib.request

    address = base_url.rstrip("/") + "/models"
    try:
        with urllib.request.urlopen(address, timeout=timeout) as answer:
            payload = json.loads(answer.read().decode("utf-8", errors="replace"))
    except (urllib.error.URLError, OSError, ValueError):
        return None
    models = [entry.get("id") for entry in payload.get("data", [])
              if isinstance(entry, dict) and entry.get("id")]
    return models or []


def model_size(name):
    """The billion count in a model's name, for putting the biggest first."""
    import re

    found = re.search(r"(\d+(?:\.\d+)?)b", name.lower())
    return float(found.group(1)) if found else 0.0


def working_model(models, try_model):
    """The biggest model that actually answers, and why the others did not.

    Bigger is usually better and occasionally impossible: a cloud model with no
    credits answers 402, and a model too big for the memory times out. Choosing
    by name alone picked the one that could not run, and the person found out
    afterwards, in a job.
    """
    problems = []
    for model in sorted(models, key=model_size, reverse=True):
        problem = try_model(model)
        if problem is None:
            return model, problems
        problems.append((model, problem))
    return None, problems


def run_local(try_model=None):
    """Use a model on this machine: no account, no key, no internet."""
    settings = dict(config.DEFAULTS)
    settings.update(config.LOCAL)
    models = probe_local(settings["base_url"])
    if models is None:
        print("There is no model service running on this machine yet.\n")
        print("Install Ollama - one line, and it runs models offline:")
        print("    curl -fsSL https://ollama.com/install.sh | sh\n")
        print("Then take a small model that fits in memory:")
        print("    ollama pull qwen2.5:0.5b\n")
        print("Then run 'cairn local' again and it will find it by itself.")
        return 1
    if not models:
        print("the service is running but has no model pulled; using "
              f"{settings['model']} (ollama pull {settings['model']})")
        path = config.save(settings)
        print(f"\nUsing {settings['model']} at {settings['base_url']}")
        print(f"Saved to {path}.")
        return 0

    print(f"found: {', '.join(models)}")
    if try_model is None:
        def try_model(model):
            """Ask the model for one word. An error here is the error a job would hit."""
            from . import api

            candidate = dict(settings)
            candidate["model"] = model
            try:
                api.chat(candidate, [{"role": "user", "content": "hi"}], [], timeout=180)
            except api.ApiError as exc:
                return str(exc)
            return None

    chosen, problems = working_model(models, try_model)
    for model, problem in problems:
        print(f"  {model} did not answer: {problem}")
    if chosen is None:
        print("\nNo model here answered, so nothing was changed. The messages above")
        print("are what each one said; the smallest usually works.")
        return 1
    settings["model"] = chosen
    path = config.save(settings)
    note = "" if config.is_local(settings["base_url"]) else ""
    print(f"\nUsing {chosen} at {settings['base_url']}")
    print(f"Saved to {path}. No key, no account.{note}")
    return 0


LATEST = "https://github.com/aliasaf-web/tessera/raw/arena/914aac2b-tessera/cairn/cairn-latest.deb"


GEMINI_PAGE = "https://aistudio.google.com/apikey"


def run_gemini(settings=None, ask=input, say=print, opener=None):
    """Point Cairn at Google's model, and prove the key works before keeping it.

    A local model on a small laptop answers in minutes, which is why somebody
    would come here. The step that matters is the check: a key with a typo in it
    otherwise shows up as a failed job later, when it looks like the agent is
    broken rather than the key.
    """
    from . import api, config

    say("A free key from Google. Three steps, in a browser:")
    say(f"  1. open {GEMINI_PAGE}")
    say("  2. sign in, then press 'Create API key'")
    say("  3. copy the key it shows you")
    say("")
    api_key = ask("Paste the key here, then press Enter: ").strip()
    if not api_key:
        say("Nothing pasted; nothing changed.")
        return 1
    candidate = dict(config.DEFAULTS)
    candidate["api_key"] = api_key
    say("")
    say(f"-- checking the key with {candidate['model']} ...")
    import time

    started = time.monotonic()
    try:
        api.chat(candidate, [{"role": "user", "content": "Reply with the word ready."}],
                 [], timeout=60, opener=opener)
    except api.ApiError as exc:
        say(f"That key did not work: {exc}")
        say("Nothing was saved. The key can be made again at the address above.")
        return 1
    spent = time.monotonic() - started
    path = config.save(candidate)
    say(f"It works: answered in {spent:.1f}s. Saved to {path}, readable only by you.")
    say("")
    say("From here the folder and the commands' output go to Google, and nothing else does.")
    return 0


def run_update(dry_run=False):
    """Take the newest Cairn and install it.

    The address does not change between versions, so this is the same command
    every time - which is what makes it something a button can do. Installation
    is apt's job, not this program's: the same reason the first install was.
    """
    import subprocess
    import tempfile
    import urllib.error
    import urllib.request

    folder = tempfile.mkdtemp(prefix="cairn-update-")
    package = os.path.join(folder, "cairn-latest.deb")
    print(f"Downloading the newest Cairn from {LATEST}")
    try:
        with urllib.request.urlopen(LATEST, timeout=60) as answer, open(package, "wb") as out:
            out.write(answer.read())
    except (urllib.error.URLError, OSError) as exc:
        print(f"Could not download it: {exc}")
        return 1
    size = os.path.getsize(package)
    if size < 2000:
        print(f"What came back is not a package ({size} bytes); nothing was installed.")
        return 1
    print(f"Got {size} bytes. The password prompt below is apt asking, not Cairn.")
    command = ["apt-get", "install", "-y", "--allow-downgrades", package]
    if dry_run:
        print("dry run:", " ".join(["sudo"] + command))
        return 0
    try:
        done = subprocess.run(["sudo"] + command, check=False)
    except OSError as exc:
        print(f"Could not run apt: {exc}")
        return 1
    if done.returncode != 0:
        print("apt did not install it; the message above is apt's own.")
        return done.returncode
    print("\nCairn is up to date.")
    return 0


def run_doctor():
    """Everything Cairn depends on, and the one command to run if one is wrong."""
    problems = []
    print(f"cairn     {__version__}")
    print(f"settings  {config.config_path()}")
    settings = config.load()
    address = settings.get("base_url", "")
    print(f"address   {address}")
    print(f"model     {settings.get('model')}")
    if not config.looks_like_address(address):
        print("\nThat address is not a web address. Run 'cairn setup' and pick one.")
        return 1

    if config.is_local(address):
        print("key       not needed, this is a model on this machine")
        models = probe_local(address)
        if models is None:
            print("\nNothing is answering there. Start ollama with:")
            print("    sudo systemctl start ollama")
            print("or point Cairn somewhere else with 'cairn setup'.")
            return 1
        print(f"models    {', '.join(models) if models else 'none pulled yet'}")
        if models and settings.get("model") not in models:
            print(f"\n{settings.get('model')} is not in that list. Run 'cairn local',")
            print("which tries each model and keeps one that answers.")
            problems.append("model")
    else:
        has_key = bool(settings.get("api_key"))
        print("key       " + (f"set, {len(settings['api_key'])} characters"
                            if has_key else "MISSING"))
        if not has_key:
            print("\nNo key set. Run 'cairn gemini' to add a free one.")
            return 1

    print("\nasking it for one word ...")
    try:
        answer = api.chat(settings,
                          [{"role": "user", "content": "Reply with the single word: ready"}],
                          tools=[], timeout=180)
    except api.ApiError as exc:
        print(f"\nIt did not answer: {exc}")
        return 1
    reply = (answer.get("content") or "").strip()[:200]
    print(f"it answered: {reply or '(nothing, which is not an error by itself)'}")

    folder = os.getcwd()
    print(f"\nfolder    {folder}")
    name, text = loop.find_memory(folder)
    notes = f"{name} ({len(text.splitlines())} lines)" if name else "none in this folder"
    print(f"notes     {notes}")
    print("\nEverything it needs is here. Start it with: cairn")
    return 0 if not problems else 1


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="cairn",
        description="An agent that works on this computer, in the folder you start it in.")
    parser.add_argument("task", nargs="*", help="what to do; with nothing, you are asked")
    parser.add_argument("--yes", action="store_true",
                        help="do not ask before writing files or running commands")
    parser.add_argument("--steps", type=int, default=25, help="most steps before stopping (25)")
    parser.add_argument("--once", action="store_true", help="one instruction, then leave")
    parser.add_argument("--api-timeout", type=int, default=None,
                        help="seconds to wait for one answer (600)")
    parser.add_argument("--no-memory", action="store_true",
                        help="ignore CAIRN.md (or AGENTS.md) in this folder")
    parser.add_argument("--timeout", type=int, default=120,
                        help="seconds one command may run (120)")
    parser.add_argument("--doctor", action="store_true", help="check the settings and the key")
    parser.add_argument("--update", action="store_true",
                        help="take the newest version and install it")
    parser.add_argument("--gemini", action="store_true",
                        help="use Google's model with a free key")
    parser.add_argument("--local", action="store_true",
                        help="use a model on this machine: no account, no key")
    parser.add_argument("--setup", action="store_true", help="say where to talk and with which key")
    parser.add_argument("--version", action="version", version=f"cairn {__version__}")
    args = parser.parse_args(argv)

    # The words people type, as opposed to the flags: "cairn local" was in the
    # instructions, so it has to work as well as "cairn --local". Without this
    # the word became a task - the model was handed "local" and answered, very
    # reasonably, that it could not help with that.
    if len(args.task) == 1 and args.task[0] in (
            "local", "setup", "doctor", "help", "update", "gemini"):
        word = args.task.pop()
        if word == "gemini":
            args.gemini = True
        elif word == "update":
            args.update = True
        elif word == "local":
            args.local = True
        elif word == "setup":
            args.setup = True
        elif word == "doctor":
            args.doctor = True
        else:
            parser.print_help()
            return 0

    if args.setup:
        return run_setup()
    settings = config.load()
    if not config.looks_like_address(settings.get("base_url", "")):
        print(f"The address in {config.config_path()} is not a web address:")
        print(f"    {settings.get('base_url')!r}")
        print("It should look like http://127.0.0.1:11434/v1 or https://...")
        print("Run 'cairn local' to point Cairn at the model on this machine.")
        return 1

    if args.gemini:
        return run_gemini()
    if args.update:
        return run_update(dry_run=os.environ.get("CAIRN_UPDATE_DRY_RUN") == "1")
    if args.local:
        return run_local()
    if args.doctor:
        return run_doctor()

    settings = config.load()
    if not settings["api_key"] and config.is_local(settings["base_url"]):
        settings["api_key"] = "local"
    if not settings["api_key"]:
        # Started from the menu for the first time, with nobody to tell it about
        # a command: asking the three questions here is the difference between
        # an app that works and an app that says "run 'cairn setup'".
        if sys.stdin.isatty():
            print("Cairn needs one thing before it can think: where to ask, and a key.\n")
            if run_setup() != 0:
                return 2
            settings = config.load()
        if not settings["api_key"]:
            print("Cairn has no key yet. Run 'cairn setup' once, or set CAIRN_API_KEY.")
            return 2

    request = " ".join(args.task).strip()
    if not request:
        print("What should I do? (one line, then Enter)")
        try:
            request = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 2
    if not request:
        return 2

    print(f"working in {os.getcwd()}")
    memory = (None, "") if args.no_memory else loop.find_memory(os.getcwd())
    if memory[0] is not None:
        lines = len(memory[1].splitlines())
        print(f"reading {memory[0]} ({lines} lines) so I know what this folder is")
    tools = Tools(os.getcwd(), ask=ask_on_terminal, auto_approve=args.yes, timeout=args.timeout)
    agent = loop.Agent(settings, tools, say=print, max_steps=args.steps, memory=memory,
                       api_timeout=args.api_timeout)

    def next_request():
        print()
        try:
            line = input("What next? (empty line or Ctrl+D to leave) ")
        except (EOFError, KeyboardInterrupt):
            print()
            return None
        return line

    try:
        if args.once:
            return agent.run(request)
        return agent.run_session(request, next_request)
    except api.ApiError as exc:
        print(f"\nStopped: {exc}")
        return 1
    except KeyboardInterrupt:
        print("\nStopped.")
        return 130


if __name__ == "__main__":
    sys.exit(main())
