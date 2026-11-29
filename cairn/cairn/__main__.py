"""The command a person runs: `cairn`."""

import argparse
import os
import sys

from . import api, config, loop
from .tools import Finished, Tools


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


def run_setup():
    settings = config.load()
    print("Cairn needs three things once. Press Enter to keep what is shown.\n")
    print("Address of the model service:")
    print("  Google (free key from aistudio.google.com): "
          "https://generativelanguage.googleapis.com/v1beta/openai")
    print("  OpenAI:  https://api.openai.com/v1")
    print("  On this machine (llama.cpp): http://127.0.0.1:8080/v1")
    for key, label in (("base_url", "Address"), ("model", "Model"), ("api_key", "API key")):
        shown = settings[key] if key != "api_key" else ("(kept)" if settings[key] else "")
        try:
            answer = input(f"{label} [{shown}]: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 1
        if answer:
            settings[key] = answer
    path = config.save(settings)
    print(f"\nSaved to {path}, readable only by you.")
    print("Check it with: cairn doctor")
    return 0


def run_doctor():
    settings = config.load()
    print(f"address: {settings['base_url']}")
    print(f"model:   {settings['model']}")
    print(f"key:     {'set, ' + str(len(settings['api_key'])) + ' characters' if settings['api_key'] else 'MISSING'}")
    if not settings["api_key"]:
        print("\nNo key yet. Run 'cairn setup' once.")
        return 1
    try:
        message = api.chat(settings, [{"role": "user", "content": "Reply with the single word: ready"}],
                           tools=[], timeout=60)
    except api.ApiError as exc:
        print(f"\nIt did not answer: {exc}")
        return 1
    print(f"\nIt answered: {(message.get('content') or '').strip()[:200] or '(nothing)'}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="cairn",
        description="An agent that works on this computer, in the folder you start it in.")
    parser.add_argument("task", nargs="*", help="what to do; with nothing, you are asked")
    parser.add_argument("--yes", action="store_true",
                        help="do not ask before writing files or running commands")
    parser.add_argument("--steps", type=int, default=25, help="most steps before stopping (25)")
    parser.add_argument("--timeout", type=int, default=120, help="seconds one command may run (120)")
    parser.add_argument("--doctor", action="store_true", help="check the settings and the key")
    parser.add_argument("--setup", action="store_true", help="say where to talk and with which key")
    parser.add_argument("--version", action="version", version="cairn 0.1.0")
    args = parser.parse_args(argv)

    if args.setup:
        return run_setup()
    if args.doctor:
        return run_doctor()

    settings = config.load()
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
    tools = Tools(os.getcwd(), ask=ask_on_terminal, auto_approve=args.yes, timeout=args.timeout)
    agent = loop.Agent(settings, tools, say=print, max_steps=args.steps)
    try:
        return agent.run(request)
    except api.ApiError as exc:
        print(f"\nStopped: {exc}")
        return 1
    except KeyboardInterrupt:
        print("\nStopped.")
        return 130


if __name__ == "__main__":
    sys.exit(main())
