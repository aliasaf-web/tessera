# Cairn

An agent that works on your own computer, in the folder you start it in. It reads
and writes files, runs commands, shows you every change and asks before making
it. One window, one box to type in, no account needed.

Install the `.deb`, then click **Cairn** in your menu. **Update Cairn** in the
same menu installs the newest version.

## The three ways it can think

`cairn setup` asks one question:

1. **A model on this machine** - no account, no key, nothing leaves the computer.
   Needs [ollama](https://ollama.com) and a small model; on a laptop without a
   graphics card an answer takes about ten seconds and a file job about a minute.
2. **Google's model** - a free key from `aistudio.google.com`, answers in a
   second or two, and sends only the folder and the commands' output to Google.
3. **Something else** - any address that speaks the OpenAI shape, including a
   `llama.cpp` server of your own.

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
