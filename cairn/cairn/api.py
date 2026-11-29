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


def request_body(settings, messages, tools, stream=False):
    return {
        "model": settings["model"],
        "messages": messages,
        "tools": tools,
        "tool_choice": "auto",
        # Said out loud rather than left to a default: a streaming answer read
        # as if it were one object is a parse error that looks like a broken
        # server.
        "stream": bool(stream),
        # A person wants the same answer to the same request, not a different
        # one each time they ask again.
        "temperature": 0,
    }


def read_stream(answer, on_text):
    """Read an answer as it arrives, and rebuild the message it makes.

    Twelve seconds of blank screen reads as a broken program. Words appearing as
    they are written read as work being done, on the same processor, at the same
    speed. Tool calls arrive in pieces too, keyed by position, so they are joined
    back together here.
    """
    content = []
    calls = {}
    for raw in answer:
        line = raw.decode("utf-8", errors="replace").strip()
        if not line.startswith("data:"):
            if line == "" or line.startswith(":"):
                continue
            # A server that ignored the request to stream sends one object.
            return None
        body = line[len("data:"):].strip()
        if body == "[DONE]":
            break
        try:
            piece = json.loads(body)
        except ValueError:
            continue
        choices = piece.get("choices") or []
        if not choices:
            continue
        delta = choices[0].get("delta") or {}
        text = delta.get("content")
        if text:
            content.append(text)
            on_text(text)
        for call in delta.get("tool_calls") or []:
            held = calls.setdefault(call.get("index", 0), {"function": {}})
            function = call.get("function") or {}
            if function.get("name"):
                held.setdefault("function", {})["name"] = function["name"]
            if function.get("arguments"):
                held["function"]["arguments"] = (
                    held["function"].get("arguments", "") + function["arguments"])
    message = {"content": "".join(content)}
    if calls:
        message["tool_calls"] = [
            {"id": f"call_{index}", "type": "function", "function": held["function"]}
            for index, held in sorted(calls.items())]
    return message


def chat(settings, messages, tools, timeout=None, opener=None, on_text=None):
    """One turn: the messages so far in, the model's answer out.

    With on_text, the answer is streamed and each piece is handed over as it
    arrives; the returned message is the same either way.
    """
    if not settings.get("api_key"):
        raise ApiError("there is no API key; run 'cairn setup' once")
    # A model on this machine can take minutes to answer the first time it is
    # loaded, and a wait that ends in "timed out" says nothing about why. The
    # limit is generous and it is in the message when it is reached.
    timeout = timeout or int(settings.get("timeout") or 600)
    url = settings["base_url"].rstrip("/") + "/chat/completions"
    data = json.dumps(request_body(settings, messages, tools,
                                   stream=on_text is not None)).encode("utf-8")
    request = urllib.request.Request(url, data=data, method="POST", headers={
        "Content-Type": "application/json",
        "Authorization": "Bearer " + settings["api_key"],
    })
    send = opener or urllib.request.urlopen
    try:
        with send(request, timeout=timeout) as answer:
            if on_text is not None:
                streamed = read_stream(answer, on_text)
                if streamed is not None:
                    return streamed
                answer.seek(0) if hasattr(answer, "seek") else None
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
