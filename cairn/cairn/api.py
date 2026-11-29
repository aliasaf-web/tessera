"""Talking to a model, in the smallest way that works.

The address, the shape of the request and the shape of the answer are OpenAI's,
because almost every provider now speaks it - Google, Groq, OpenRouter, and
llama.cpp on your own machine all do. That means one client, and changing
provider is one line of configuration rather than a rewrite.
"""

import json
import urllib.error
import urllib.request


class ApiError(Exception):
    """The model could not be asked, with the reason in a sentence."""


def request_body(settings, messages, tools):
    return {
        "model": settings["model"],
        "messages": messages,
        "tools": tools,
        "tool_choice": "auto",
        # A person wants the same answer to the same request, not a different
        # one each time they ask again.
        "temperature": 0,
    }


def chat(settings, messages, tools, timeout=180, opener=None):
    """One turn: the messages so far in, the model's answer out."""
    if not settings.get("api_key"):
        raise ApiError("there is no API key; run 'cairn setup' once")
    url = settings["base_url"].rstrip("/") + "/chat/completions"
    data = json.dumps(request_body(settings, messages, tools)).encode("utf-8")
    request = urllib.request.Request(url, data=data, method="POST", headers={
        "Content-Type": "application/json",
        "Authorization": "Bearer " + settings["api_key"],
    })
    send = opener or urllib.request.urlopen
    try:
        with send(request, timeout=timeout) as answer:
            payload = json.loads(answer.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
        except OSError:
            pass
        if exc.code in (401, 403):
            raise ApiError("the key was refused by the provider "
                           f"({exc.code}). Check it with 'cairn doctor'.") from exc
        raise ApiError(f"the provider answered {exc.code}: {detail or exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise ApiError(f"could not reach {url}: {exc.reason}") from exc
    except (OSError, ValueError) as exc:
        raise ApiError(f"could not read the answer from {url}: {exc}") from exc

    try:
        message = payload["choices"][0]["message"]
    except (KeyError, IndexError, TypeError) as exc:
        raise ApiError(f"the answer was not the shape expected: {str(payload)[:300]}") from exc
    if not isinstance(message, dict):
        raise ApiError(f"the answer was not the shape expected: {str(payload)[:300]}")
    return message
