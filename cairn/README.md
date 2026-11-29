# Cairn

A small agent that works on the computer it is started on. You say what you
want in one line; it reads files, writes files and runs commands in the folder
you started it in, asking before each change.

It is not a chat window bolted onto a model. It is the loop that matters: look,
change one thing, check the result, then the next thing — and say plainly when
something cannot be done rather than claiming it was.

## What it needs

One address, one model, one key. `cairn setup` asks for the three and keeps them
in `~/.config/cairn/config.json`, readable by you alone. A free key from
<https://aistudio.google.com> works with the default address; OpenAI, Groq,
OpenRouter and a llama.cpp server on your own machine all use the same
OpenAI-compatible shape.

```sh
cairn setup     # once
cairn doctor    # check the key answers
cairn           # then just say what you want
```

## What it knows before you ask

Put a `CAIRN.md` (or `AGENTS.md`) in a folder and Cairn reads it at the start of
every session, as part of what it is told. That is where the things a listing
cannot show belong: what the project is, how it is built, what is broken, what
not to touch. Without it, a small model works all of that out from file names —
and works it out wrong.

```markdown
# This folder

A Wayland desktop for old laptops. Build: `meson setup build && ninja -C build`.
The panel lives in shell/, the compositor in compositor/. Do not edit data/.
Known broken: keyboard shortcuts in a real session.
```

Keep it short. It is read every time, and it takes the place of reading the
project.

## What it will and will not do

- It works only inside the folder it was started in. Absolute paths and `..` are
  refused, not quietly rewritten.
- Writing a file shows a diff first; running a command shows the command first.
  Enter means No. `--yes` skips the questions, and should be used the way you
  would use `rm -rf`.
- One command may run for 120 seconds by default; `--timeout` changes that.
- A run stops after 25 steps (`--steps`), so a model going in circles cannot go
  in circles all night.

## Tests

```sh
python3 -m unittest discover -s tests -t .
```

The model itself is replaced by a script in the tests, so they check the loop,
the refusals and the limits rather than somebody else's server.
