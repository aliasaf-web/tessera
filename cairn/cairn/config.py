"""Where Cairn keeps what it needs to start.

One file, three answers: which address to talk to, which model, and the key.
Environment variables win over the file, because a person running it once with a
different key should not have to edit a file to do it.
"""

import json
import os
import pathlib
import stat

# The defaults a person with a free Google AI Studio key can use unchanged. The
# address is Gemini's OpenAI-compatible endpoint, so the same code works against
# OpenAI, Groq, OpenRouter or a llama.cpp server by changing one line.
DEFAULTS = {
    "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
    "model": "gemini-2.5-flash",
    "api_key": "",
}


# A model running on this same machine. Ollama speaks the same OpenAI-compatible
# shape as everybody else, on its own port, and needs no account of any kind.
LOCAL = {
    "base_url": "http://127.0.0.1:11434/v1",
    "model": "qwen2.5:0.5b",
    "api_key": "local",
}


def looks_like_address(base_url):
    """A web address, or not one at all.

    A setup prompt answered in the wrong order once put the model's name where
    the address belongs, and the failure surfaced much later as
    "unknown url type: qwen2.5" - which says nothing to anybody.
    """
    return isinstance(base_url, str) and base_url.startswith(("http://", "https://"))


def is_local(base_url):
    """True when the address is this machine, where no key means anything."""
    return any(host in base_url for host in ("127.0.0.1", "localhost", "::1"))


def config_path():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(
        os.path.expanduser("~"), ".config")
    return pathlib.Path(base) / "cairn" / "config.json"


def load():
    """The settings in force: file first, environment over it."""
    settings = dict(DEFAULTS)
    path = config_path()
    try:
        stored = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        stored = {}
    if isinstance(stored, dict):
        for key in DEFAULTS:
            if isinstance(stored.get(key), str) and stored[key]:
                settings[key] = stored[key]
    for key, name in (("base_url", "CAIRN_BASE_URL"), ("model", "CAIRN_MODEL"),
                      ("api_key", "CAIRN_API_KEY")):
        if os.environ.get(name):
            settings[key] = os.environ[name]
    settings["base_url"] = settings["base_url"].rstrip("/")
    return settings


def save(settings):
    """Writes the file readable by its owner only: it holds a key.

    A key in a world-readable file is a key given away, and this is the kind of
    mistake that is invisible until it matters.
    """
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    return path
