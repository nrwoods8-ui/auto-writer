---
name: auto-writer
description: Types a given text into a Google Doc live, one character every 0.75 seconds, for screen-recorded typing footage, and works in one natural-looking grammar mistake every 20th word that stays in. Use whenever the user runs /auto-writer, or wants a script, story or any other text typed out letter by letter in Google Docs for a video, demo or recording, even if they don't name the skill.
---

# Auto-writer

Types the user's text into a Google Doc one character at a time, 0.75 s apart (spaces, punctuation and line breaks count as characters), so it can be screen-recorded. Once per 20 words it types a grammar mistake instead of the right word and leaves it there. Nothing gets corrected afterwards.

How it works: `scripts/auto_writer.py` works out the final text, mistakes included, and writes `typer.js`. A single `javascript_tool` call runs `typer.js` inside the Docs tab. It starts a typing loop in the page and returns at once, so the page's clock sets the pace, not tool calls. Your part is choosing good mistakes and keeping the run on track.

Below, `<skill>` is this skill's folder and `RUN` is a fresh working folder (the session scratchpad if there is one, otherwise `mktemp -d`). Run the script with Python 3.10+, e.g. `uv run --python 3.12 <skill>/scripts/auto_writer.py ...`.

## What you need

- **The text**: pasted after `/auto-writer`, or a file path. If there is none, ask for it.
- **The doc**: a docs.google.com link. With no link, make a new doc at `https://docs.new`.
- **Claude in Chrome**, signed in to Google. Load its tools in one ToolSearch call (`tabs_context_mcp`, `tabs_create_mcp`, `navigate`, `computer`, `javascript_tool`). If it isn't connected, tell the user how to connect it and stop.

## 1. Save the text and split it

Write the text exactly as given to `RUN/text.txt` with the Write tool (don't tidy it), then:

```bash
uv run --python 3.12 <skill>/scripts/auto_writer.py split RUN/text.txt
```

It prints the words numbered in stretches of 20. The 20th word of each full stretch, its mistake slot, is shown in brackets. `(x)` marks a word with no letters. A final stretch shorter than 20 gets no mistake.

## 2. Pick one grammar mistake per full stretch

- Put it on the slot word. If that word can't carry a natural slip (a name, a number, or a word where any change would read as a spelling typo), use the nearest earlier word in the same stretch that can.
- Make it a grammar slip, not a spelling typo: subject-verb agreement (was/were, goes/go), a wrong verb form (could have -> could of, saw -> seen), a homophone (their/there/they're, its/it's, your/you're, then/than, to/too), an article (an -> a before a vowel), a plural or possessive (two dogs -> two dog), less/fewer, I/me. Dropping a small word also counts ("went to the store" without "the").
- It should be the kind of slip a person makes typing fast: the sentence stays readable and means the same thing.
- Mix the kinds rather than repeating one.
- Avoid slips Docs autocorrects straight back (a lone `i`, misspellings like `teh` or `dont`), because they'd vanish on camera.

Write `RUN/mistakes.json`. `becomes` replaces just the word: punctuation stuck to it stays, capitalisation is matched, and `""` drops the word.

```json
[
  {"word": 20, "becomes": "was"},
  {"word": 40, "becomes": "their"},
  {"word": 58, "becomes": ""}
]
```

## 3. Open the doc

Get tab context (`createIfEmpty: true`), open a new tab, navigate to the link or `https://docs.new`, then take a screenshot.

- A Google sign-in page means the user has to sign in themselves in Chrome; wait for them.
- A view-only doc can't be typed into: stop and say so.
- Click into the document body. In an empty doc the caret is ready. If the doc already has content, press `cmd+ArrowDown` (Windows: `ctrl+End`) to reach the end, then `Enter` for a new paragraph, so the text is appended and nothing existing is touched.

## 4. Build the run

```bash
uv run --python 3.12 <skill>/scripts/auto_writer.py build RUN/text.txt RUN/mistakes.json --out RUN/out
```

A `PlanError` names the problem (a stretch without a mistake, two in one stretch, a word with nothing to get wrong...): fix `mistakes.json` and rerun. Success writes `final.txt`, `typer.js` and `verify.js`, and prints the character count, the running time and the mistake list.

Before starting, tell the user in a few lines how long it will take and that:
- the Chrome window has to stay on screen with the doc tab in front. Chrome counts a minimized or fully covered window as hidden and slows its timers, which drops the pace to about one letter a second;
- nobody should click, type in or reload the doc while it runs (keystrokes land wherever the caret is, and a reload ends the run);
- if they don't want the slips underlined on camera, they can turn off Tools > Spelling and grammar > Show spelling suggestions / Show grammar suggestions first.

Then ask whether to start, since they'll usually want to begin recording first. If they already said to start right away, skip the question.

## 5. Start typing

Read `RUN/out/typer.js` and pass the whole file, unchanged, as `text` to `javascript_tool` on the doc tab. It returns straight away with `{started: true, total, etaSec}` while the typing carries on in the page. If it returns `started: false`, read `error`: either a run is already going (check its status), or the tab isn't a Docs editor.

Wait it out without polling. If you can run a background shell command, start `sleep <etaSec + 15>` in the background and check the status when it ends. Otherwise check every few minutes at most.

Status (run with `javascript_tool`):

```js
const r = window.__autowriter;
r ? {typed: r.typed, total: r.total, done: r.done, stopped: !!r.stopped, error: r.error ?? null, remainingSec: Math.round((r.total - r.typed) * r.delayMs / 1000), paceSec: r.typed ? Math.round(((r.finishedAt ?? Date.now()) - r.startedAt) / r.typed) / 1000 : null} : {running: false}
```

If `paceSec` is well above the delay (around 1.0 instead of 0.75), the window has been hidden or covered. Tell the user so they can bring it back on screen.

Stop, if the user asks:

```js
if (window.__autowriter) window.__autowriter.stop = true; 'stopping'
```

**Resuming** after a stop, an error or a reload: work out how many characters of `final.txt` are already in the doc (from `typed` in the status, added across runs; after a reload the status is gone, so compare the end of the doc with `final.txt`). Click into the body, press `cmd+ArrowDown`, rebuild with `--skip <that count>`, and run the new `typer.js`.

## 6. Verify and report

Run the contents of `RUN/out/verify.js` with `javascript_tool` on the doc tab. It reads the doc and checks that it ends with `final.txt` (smart quotes, spacing and capitals ignored).

- `ok: true`: done.
- `ok: false` with a `docTail`: compare it with the end of `final.txt` and tell the user what differs. The usual causes are Docs autocorrecting a slip back, a line starting with "1." or "-" turning into a list, or `--` becoming a dash.
- `status` not 200: check the end of the doc with a screenshot instead.

Report the doc link, how long the run took, and the mistakes (right word -> wrong word). Leave the tab open.

## Notes

- **Pace.** Words average about six keystrokes with the space, so roughly 4.5 s per word and 13 words a minute: a 500-word script takes 35-40 minutes.
- **Flags.** `--every` (words per mistake, default 20; pass the same value to `split` and `build`), `--delay` (seconds per character, default 0.75), `--skip` (characters already typed, for resuming).
- **Drift.** If the page falls behind (a hidden or covered window, a busy machine), the loop carries on at 0.75 s from where it is rather than bursting to catch up. In testing, a fully visible tab kept 0.75 s to within a few milliseconds.
- Emoji and other characters outside the basic Unicode plane are untested.
