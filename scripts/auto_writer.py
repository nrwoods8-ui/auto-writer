#!/usr/bin/env python3
"""Planner for the /auto-writer skill.

Prepares a run that types a text into a Google Doc one character at a time
(0.75 s apart by default) for screen-recorded footage, with one grammar
mistake per 20 words that is typed as-is and left in.

Commands:
  split TEXT            number the words in stretches of 20 and mark each mistake slot
  build TEXT MISTAKES   apply the mistakes, then write final.txt, typer.js and verify.js
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

__all__ = [
    "Chunk",
    "Mistake",
    "PlanError",
    "Word",
    "apply_mistakes",
    "chunk_words",
    "load_mistakes",
    "main",
    "normalize",
    "tokenize",
    "typer_js",
    "validate_mistakes",
    "verify_js",
]

BOM = chr(0xFEFF)
SINGLE_QUOTES = chr(0x2018) + chr(0x2019)
DOUBLE_QUOTES = chr(0x201C) + chr(0x201D)
EDGE_PUNCT = re.compile(r"^(\W*)(.*?)(\W*)$", re.DOTALL)


class PlanError(ValueError):
    """The mistakes file does not fit the text."""


@dataclass(frozen=True)
class Word:
    index: int  # 1-based position in the whole text
    token: str  # the word as written, edge punctuation included
    sep: str  # what follows it: " ", one or more "\n", or "" at the very end

    @property
    def parts(self) -> tuple[str, str, str]:
        """(leading punctuation, core word, trailing punctuation)."""
        match = EDGE_PUNCT.match(self.token)
        if match is None:  # the pattern matches any string; this keeps type checkers honest
            raise PlanError(f"cannot split {self.token!r}")
        return match.group(1), match.group(2), match.group(3)

    @property
    def core(self) -> str:
        return self.parts[1]


@dataclass(frozen=True)
class Chunk:
    number: int
    words: tuple[Word, ...]
    full: bool

    @property
    def first(self) -> int:
        return self.words[0].index

    @property
    def last(self) -> int:
        return self.words[-1].index


@dataclass(frozen=True)
class Mistake:
    word: int  # global word number
    becomes: str  # what the word turns into; "" drops it


def tokenize(text: str) -> list[Word]:
    """Split text into words, remembering whether a space or paragraph break follows each."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    pieces = re.findall(r"\S+|\s+", text)
    words: list[Word] = []
    for i, piece in enumerate(pieces):
        if piece[0].isspace():
            continue
        following = pieces[i + 1] if i + 1 < len(pieces) else ""
        newlines = following.count("\n")
        sep = "\n" * newlines if newlines else (" " if following else "")
        words.append(Word(len(words) + 1, piece, sep))
    return words


def chunk_words(words: list[Word], every: int) -> list[Chunk]:
    chunks = []
    for number, start in enumerate(range(0, len(words), every), start=1):
        group = tuple(words[start : start + every])
        chunks.append(Chunk(number, group, len(group) == every))
    return chunks


def match_case(original: str, replacement: str) -> str:
    if len(original) > 1 and original.isupper():
        return replacement.upper()
    if original[:1].isupper():
        return replacement[:1].upper() + replacement[1:]
    return replacement


def check_mistake(mistake: Mistake, words: list[Word], every: int) -> Mistake:
    """Validate one mistake and return it with its case matched to the original word."""
    if not 1 <= mistake.word <= len(words):
        raise PlanError(f"word {mistake.word} does not exist (the text has {len(words)} words)")
    chunk = chunk_words(words, every)[(mistake.word - 1) // every]
    if not chunk.full:
        raise PlanError(f"word {mistake.word} is in the short final stretch, which gets no mistake")
    word = words[mistake.word - 1]
    if not any(ch.isalpha() for ch in word.core):
        raise PlanError(f"word {mistake.word} ({word.token!r}) has no letters to get wrong")
    becomes = mistake.becomes.strip()
    if "\n" in becomes or "\r" in becomes:
        raise PlanError(f"the mistake for word {mistake.word} can't contain a line break")
    if becomes.lower() == word.core.lower():
        raise PlanError(f"the mistake for word {mistake.word} is the same word")
    lead, _, trail = word.parts
    if not becomes and (lead or trail or mistake.word == 1):
        raise PlanError(f"word {mistake.word} can't be dropped: only a bare word after the first can")
    return Mistake(mistake.word, match_case(word.core, becomes))


def validate_mistakes(mistakes: list[Mistake], words: list[Word], every: int) -> dict[int, Mistake]:
    """Check every mistake and that each full stretch has exactly one. Keyed by stretch number."""
    checked: dict[int, Mistake] = {}
    for mistake in mistakes:
        good = check_mistake(mistake, words, every)
        stretch = (good.word - 1) // every + 1
        if stretch in checked:
            raise PlanError(f"stretch {stretch} has more than one mistake")
        checked[stretch] = good
    missing = [c for c in chunk_words(words, every) if c.full and c.number not in checked]
    if missing:
        raise PlanError("no mistake for words " + ", ".join(f"{c.first}-{c.last}" for c in missing))
    return checked


def load_mistakes(path: Path) -> list[Mistake]:
    with path.open(encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, list):
        raise PlanError("the mistakes file must hold a JSON list")
    mistakes = []
    for item in data:
        try:
            mistakes.append(Mistake(int(item["word"]), str(item["becomes"])))
        except (KeyError, TypeError, ValueError) as err:
            raise PlanError(f"bad mistake entry {item!r}: needs word and becomes") from err
    return mistakes


def apply_mistakes(words: list[Word], mistakes: dict[int, Mistake]) -> str:
    """The text exactly as it will be typed, mistakes included."""
    by_word = {m.word: m.becomes for m in mistakes.values()}
    pieces: list[list[str]] = []  # [token, separator]
    for word in words:
        if by_word.get(word.index) == "":
            if word.sep != " " and pieces:
                pieces[-1][1] = word.sep  # keep the paragraph break of a dropped last word
            continue
        lead, core, trail = word.parts
        pieces.append([lead + by_word.get(word.index, core) + trail, word.sep])
    return "".join(token + sep for token, sep in pieces)


def normalize(text: str) -> str:
    """Flatten what Docs changes on its own: BOM, smart quotes, spacing, auto-capitals."""
    text = text.replace(BOM, "")
    text = re.sub(f"[{SINGLE_QUOTES}]", "'", text)
    text = re.sub(f"[{DOUBLE_QUOTES}]", '"', text)
    return re.sub(r"\s+", " ", text).strip().lower()


TYPER_TEMPLATE = r"""const TEXT = __TEXT__;
const DELAY_MS = __DELAY_MS__;
let result;
const prev = window.__autowriter;
const frame = document.querySelector('.docs-texteventtarget-iframe');
if (prev && !prev.done) {
  result = {started: false, error: 'an auto-writer run is already typing in this tab', typed: prev.typed, total: prev.total};
} else if (!frame) {
  result = {started: false, error: 'no Google Docs editor in this tab'};
} else {
  const press = (ch) => {
    const doc = frame.contentDocument;
    const el = doc.activeElement || doc.body;
    if (ch === '\n') {
      const o = {key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true, cancelable: true};
      el.dispatchEvent(new KeyboardEvent('keydown', o));
      el.dispatchEvent(new KeyboardEvent('keypress', {...o, charCode: 13}));
      el.dispatchEvent(new KeyboardEvent('keyup', o));
      return;
    }
    const c = ch.codePointAt(0);
    el.dispatchEvent(new KeyboardEvent('keypress', {key: ch, charCode: c, keyCode: c, which: c, bubbles: true, cancelable: true}));
  };
  const chars = Array.from(TEXT);
  const run = window.__autowriter = {total: chars.length, typed: 0, done: false, delayMs: DELAY_MS, startedAt: Date.now()};
  (async () => {
    let due = Date.now();
    try {
      for (const ch of chars) {
        if (run.stop) { run.stopped = true; break; }
        const wait = due - Date.now();
        if (wait > 0) await new Promise((resolve) => setTimeout(resolve, wait));
        press(ch);
        run.typed += 1;
        due += DELAY_MS;
        if (Date.now() > due) due = Date.now() + DELAY_MS;  // fell behind: keep the pace, never burst
      }
    } catch (err) {
      run.error = String(err);
    }
    run.done = true;
    run.finishedAt = Date.now();
  })();
  result = {started: true, total: chars.length, etaSec: Math.round((chars.length * DELAY_MS) / 1000)};
}
result
"""


def typer_js(text: str, delay: float, skip: int = 0) -> str:
    """JS for javascript_tool that starts typing `text` in the page and returns at once."""
    remaining = "".join(list(text)[skip:])
    return TYPER_TEMPLATE.replace("__DELAY_MS__", str(round(delay * 1000))).replace(
        "__TEXT__", json.dumps(remaining, ensure_ascii=False)
    )


VERIFY_TEMPLATE = r"""const id = location.pathname.split('/')[3];
const res = await fetch(`/document/d/${id}/mobilebasic`, {credentials: 'include'});
const html = res.ok ? await res.text() : '';
const at = html.indexOf('class="doc-content"');
let body = at < 0 ? '' : html.slice(html.indexOf('>', at) + 1);
body = body.replace(/<(script|style)[\s\S]*?<\/\1>/gi, ' ')
  .replace(/<\/(p|div|li|h[1-6]|tr)>|<br\s*\/?>/gi, '\n').replace(/<[^>]*>/g, '');
const named = {amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' '};
body = body.replace(/&(#x[0-9a-f]+|#\d+|[a-z]+);/gi, (m, e) => e[0] !== '#' ? (named[e.toLowerCase()] ?? m)
  : String.fromCodePoint(/x/i.test(e[1]) ? parseInt(e.slice(2), 16) : parseInt(e.slice(1), 10)));
const cls = (...codes) => new RegExp('[' + String.fromCharCode(...codes) + ']', 'g');
const norm = body.replace(cls(0xfeff), '').replace(cls(0x2018, 0x2019), "'").replace(cls(0x201c, 0x201d), '"')
  .replace(/\s+/g, ' ').trim().toLowerCase();
const chars = Array.from(norm);
const tail = chars.slice(-__LEN__).join('');
const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(tail));
const hex = Array.from(new Uint8Array(digest)).map(b => b.toString(16).padStart(2, '0')).join('');
const ok = hex === '__HASH__';
({ok, status: res.status, docChars: chars.length, expectedChars: __LEN__,
  docTail: ok ? undefined : chars.slice(-300).join('')})
"""


def verify_js(expected: str) -> str:
    """JS for javascript_tool: checks the doc ends with the expected text, without embedding it.

    Reads the doc's mobilebasic view (same origin; the txt export is CORS-blocked) and
    compares hashes in the page, because the extension filters hash-like return values.
    """
    norm = normalize(expected)
    digest = hashlib.sha256(norm.encode("utf-8")).hexdigest()
    return VERIFY_TEMPLATE.replace("__LEN__", str(len(norm))).replace("__HASH__", digest)


def print_split(words: list[Word], every: int) -> None:
    print(f"{len(words)} words; slot = last word of each full stretch of {every}; x = no letters")
    for chunk in chunk_words(words, every):
        label = "1 mistake" if chunk.full else "short final stretch, no mistake"
        print(f"\nwords {chunk.first}-{chunk.last}: {label}")
        cells = []
        for word in chunk.words:
            cell = f"{word.index}:{word.token}"
            if not any(ch.isalpha() for ch in word.core):
                cell += "(x)"
            cells.append(f"[{cell} <- slot]" if chunk.full and word.index == chunk.last else cell)
        print("  " + "  ".join(cells))


def write_file(path: Path, content: str) -> None:
    with path.open("w", encoding="utf-8") as fh:
        fh.write(content)


def cmd_build(args: argparse.Namespace) -> None:
    words = tokenize(Path(args.text).read_text(encoding="utf-8"))
    mistakes = validate_mistakes(load_mistakes(Path(args.mistakes)), words, args.every)
    final = apply_mistakes(words, mistakes)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    write_file(out / "final.txt", final)
    write_file(out / "typer.js", typer_js(final, args.delay, args.skip))
    write_file(out / "verify.js", verify_js(final))
    to_type = max(len(final) - args.skip, 0)
    print(f"wrote final.txt, typer.js, verify.js to {out}")
    print(f"{to_type} characters at {args.delay:g}s each: ~{to_type * args.delay / 60:.1f} min")
    for mistake in sorted(mistakes.values(), key=lambda m: m.word):
        new = repr(mistake.becomes) if mistake.becomes else "(dropped)"
        print(f"  word {mistake.word:>5}: {words[mistake.word - 1].core!r} -> {new}")


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    split = sub.add_parser("split", help="number the words and mark the mistake slots")
    split.add_argument("text")
    split.add_argument("--every", type=int, default=20, help="words per mistake")
    build = sub.add_parser("build", help="write typer.js, verify.js and final.txt")
    build.add_argument("text")
    build.add_argument("mistakes")
    build.add_argument("--out", required=True)
    build.add_argument("--every", type=int, default=20, help="words per mistake")
    build.add_argument("--delay", type=float, default=0.75, help="seconds between characters")
    build.add_argument("--skip", type=int, default=0, help="resume: characters already typed")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    try:
        match args.command:
            case "split":
                print_split(tokenize(Path(args.text).read_text(encoding="utf-8")), args.every)
            case "build":
                cmd_build(args)
    except PlanError as err:
        print(f"PlanError: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
