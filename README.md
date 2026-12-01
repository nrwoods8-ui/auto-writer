# auto-writer

A [Claude Code](https://claude.com/claude-code) skill that types a text into a Google Doc one character at a time, 0.75 s per keystroke, for screen-recorded typing footage. On every 20th word it types a natural grammar slip (their/there, was/were, a/an, a dropped "the") and leaves it in, so the footage doesn't look machine-perfect.

It's built for videos and demos. Please don't use it to misrepresent how a document was written.

## What you need

- Claude Code (CLI or desktop app)
- The [Claude in Chrome](https://chromewebstore.google.com/detail/fcoeoabgfenejglbffodgkkbkcdhcgfn) extension, connected to Claude Code and running in a Chrome profile signed in to Google
- Python 3.10+ (the skill runs its script with [uv](https://docs.astral.sh/uv/): `uv run --python 3.12`)

## Install

```bash
git clone https://github.com/nrwoods8-ui/auto-writer ~/.claude/skills/auto-writer
```

## Use

In Claude Code:

```
/auto-writer <your text>
```

Add a Google Doc link to type into an existing doc (the text is appended at the end). Without one, a new doc is created.

Claude then:

1. numbers the words in stretches of 20 and picks one grammar slip per stretch, on the 20th word or the nearest one that takes a natural slip;
2. opens the doc in Chrome and tells you how long the run will take;
3. waits for your go, so you can start recording;
4. starts the typing with a single in-page call, so the pace comes from the page's clock, not from tool calls;
5. checks the finished doc against the expected text and lists the slips it made.

## Filming tips

- Keep the Chrome window on screen with the doc tab in front. Chrome slows timers in minimized or fully covered windows, which drops the pace to about one letter per second.
- Don't click, type in or reload the doc while it runs. Keystrokes land wherever the caret is, and a reload ends the run (it can be resumed).
- To hide the red and blue underlines on camera, turn off Tools > Spelling and grammar > Show spelling suggestions / Show grammar suggestions.
- Spaces and punctuation count as keystrokes, so it averages about 13 words a minute. A 500-word script takes 35 to 40 minutes.

## How it works

| File | Role |
|---|---|
| `SKILL.md` | The instructions Claude follows |
| `scripts/auto_writer.py` | `split` lists the words and mistake slots. `build` applies the chosen slips and writes `final.txt`, `typer.js` and `verify.js` |
| `typer.js` (generated) | Dispatches keypress events into the Docs editor's text-input frame on a fixed 0.75 s schedule, and exposes progress on `window.__autowriter` |
| `verify.js` (generated) | Reads the doc's `mobilebasic` view and compares a hash of the expected text inside the page |

Options for `build`: `--every` (words per slip, default 20), `--delay` (seconds per character, default 0.75) and `--skip` (characters already typed, for resuming).

## Limitations

- It relies on Google Docs accepting synthetic keypress events in its input frame. That behaviour is undocumented: it was tested in December 2026 in Chrome on macOS and could break if Google changes the editor.
- Lines starting with `1.` or `-` become Docs lists, and Docs may autocorrect some slips back.
- Emoji and other characters outside the basic Unicode plane are untested.

## Development

```bash
uv run --python 3.12 --with pytest pytest tests
```

## License

[MIT](LICENSE)
