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
        # Said out loud rather than left to a default: a streaming answer read
        # as if it were one object is a parse error that looks like a broken
        # server.
        "stream": False,
        # A person wants the same answer to the same request, not a different
        # one each time they ask again.
        "temperature": 0,
    }


def chat(settings, messages, tools, timeout=None, opener=None):
    """One turn: the messages so far in, the model's answer out."""
    if not settings.get("api_key"):
        raise ApiError("there is no API key; run 'cairn setup' once")
    # A model on this machine can take minutes to answer the first time it is
    # loaded, and a wait that ends in "timed out" says nothing about why. The
    # limit is generous and it is in the message when it is reached.
    timeout = timeout or int(settings.get("timeout") or 600)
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
        reason = getattr(exc, "reason", exc)
        if "timed out" in str(reason).lower():
            raise ApiError(
                f"no answer within {timeout} seconds. On this machine that usually means "
                "the model is bigger than the memory can hold: a smaller one will answer. "
                "The limit can be raised with --api-timeout.") from exc
        raise ApiError(f"could not reach {url}: {reason}") from exc
    except (OSError, ValueError) as exc:
        raise ApiError(f"could not read the answer from {url}: {exc}") from exc

    try:
        message = payload["choices"][0]["message"]
    except (KeyError, IndexError, TypeError) as exc:
        raise ApiError(f"the answer was not the shape expected: {str(payload)[:300]}") from exc
    if not isinstance(message, dict):
        raise ApiError(f"the answer was not the shape expected: {str(payload)[:300]}")
    return message
