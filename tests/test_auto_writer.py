"""Tests for the /auto-writer planner. Run: uv run --python 3.12 --with pytest pytest <skill>/tests"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import auto_writer as aw

TEXT = "The dogs were happy. They ran to the park and played until the sun went down.\n\nThen they slept all night."
# 21 words: with every=4 there are five full stretches (1-4 ... 17-20) and a short one (word 21).
FULL_SET = [
    aw.Mistake(3, "was"),
    aw.Mistake(8, "to"),
    aw.Mistake(11, "plays"),
    aw.Mistake(14, "son"),
    aw.Mistake(20, ""),
]


class TestTokenize:
    def test_numbers_words_from_one(self) -> None:
        assert [w.index for w in aw.tokenize(TEXT)[:3]] == [1, 2, 3]

    def test_collapses_runs_of_spaces_to_one(self) -> None:
        assert [w.sep for w in aw.tokenize("a   b")] == [" ", ""]

    def test_keeps_paragraph_breaks_as_newlines(self) -> None:
        assert aw.tokenize("one\n\ntwo")[0].sep == "\n\n"

    def test_splits_edge_punctuation_from_the_core(self) -> None:
        assert aw.Word(1, '"dog."', "").parts == ('"', "dog", '."')


class TestValidateMistakes:
    @pytest.fixture
    def words(self) -> list[aw.Word]:
        return aw.tokenize(TEXT)

    def test_accepts_one_mistake_per_full_stretch(self, words: list[aw.Word]) -> None:
        assert sorted(aw.validate_mistakes(FULL_SET, words, 4)) == [1, 2, 3, 4, 5]

    def test_matches_the_case_of_the_original_word(self, words: list[aw.Word]) -> None:
        swapped = [aw.Mistake(1, "a"), *FULL_SET[1:]]
        assert aw.validate_mistakes(swapped, words, 4)[1].becomes == "A"

    def test_rejects_a_stretch_without_a_mistake(self, words: list[aw.Word]) -> None:
        with pytest.raises(aw.PlanError, match="no mistake for words 17-20"):
            aw.validate_mistakes(FULL_SET[:4], words, 4)

    def test_rejects_two_mistakes_in_one_stretch(self, words: list[aw.Word]) -> None:
        with pytest.raises(aw.PlanError, match="more than one"):
            aw.validate_mistakes([*FULL_SET, aw.Mistake(2, "dog")], words, 4)

    def test_rejects_a_mistake_in_the_short_final_stretch(self, words: list[aw.Word]) -> None:
        with pytest.raises(aw.PlanError, match="short final stretch"):
            aw.validate_mistakes([*FULL_SET, aw.Mistake(21, "nights")], words, 4)

    def test_rejects_a_word_that_does_not_exist(self, words: list[aw.Word]) -> None:
        with pytest.raises(aw.PlanError, match="does not exist"):
            aw.validate_mistakes([aw.Mistake(99, "x")], words, 4)

    def test_rejects_the_same_word(self, words: list[aw.Word]) -> None:
        with pytest.raises(aw.PlanError, match="same word"):
            aw.validate_mistakes([aw.Mistake(3, "Were")], words, 4)

    def test_rejects_a_word_without_letters(self) -> None:
        with pytest.raises(aw.PlanError, match="no letters"):
            aw.validate_mistakes([aw.Mistake(3, "twelve")], aw.tokenize("we saw 12 cats"), 4)

    def test_rejects_dropping_a_word_with_punctuation(self, words: list[aw.Word]) -> None:
        with pytest.raises(aw.PlanError, match="can't be dropped"):
            aw.validate_mistakes([aw.Mistake(4, "")], words, 4)


class TestApplyMistakes:
    def test_types_the_mistakes_and_keeps_punctuation_and_paragraphs(self) -> None:
        words = aw.tokenize(TEXT)
        final = aw.apply_mistakes(words, aw.validate_mistakes(FULL_SET, words, 4))
        assert (
            final
            == "The dogs was happy. They ran to to park and plays until the son went down.\n\nThen they slept night."
        )

    def test_dropping_a_paragraph_final_word_keeps_the_break(self) -> None:
        words = aw.tokenize("we went home\n\nlater")
        assert aw.apply_mistakes(words, {1: aw.Mistake(3, "")}) == "we went\n\nlater"


class TestTyperJs:
    def test_embeds_the_text_as_a_js_string(self) -> None:
        script = aw.typer_js('He said "hi".\nBye', 0.75)
        assert 'const TEXT = "He said \\"hi\\".\\nBye";' in script

    def test_converts_the_delay_to_milliseconds(self) -> None:
        assert "const DELAY_MS = 750;" in aw.typer_js("abc", 0.75)

    def test_skips_characters_already_typed(self) -> None:
        assert 'const TEXT = "lo";' in aw.typer_js("hello", 0.75, skip=3)


class TestVerify:
    def test_normalize_flattens_smart_quotes_spacing_and_case(self) -> None:
        raw = chr(0xFEFF) + chr(0x201C) + "Hi" + chr(0x201D) + "  it" + chr(0x2019) + "s\r\n me "
        assert aw.normalize(raw) == '"hi" it\'s me'

    def test_verify_js_embeds_the_hash_not_the_text(self) -> None:
        script = aw.verify_js("Secret words here.")
        digest = hashlib.sha256(b"secret words here.").hexdigest()
        assert digest in script and "Secret" not in script


class TestCli:
    def write_inputs(self, tmp_path: Path, entries: list[dict[str, object]]) -> tuple[Path, Path]:
        text = tmp_path / "text.txt"
        text.write_text(TEXT, encoding="utf-8")
        found = tmp_path / "mistakes.json"
        found.write_text(json.dumps(entries), encoding="utf-8")
        return text, found

    def test_build_writes_final_text_typer_and_verifier(self, tmp_path: Path) -> None:
        entries: list[dict[str, object]] = [{"word": m.word, "becomes": m.becomes} for m in FULL_SET]
        text, found = self.write_inputs(tmp_path, entries)
        out = tmp_path / "out"
        code = aw.main(["build", str(text), str(found), "--out", str(out), "--every", "4"])
        assert (code, sorted(p.name for p in out.iterdir())) == (0, ["final.txt", "typer.js", "verify.js"])

    def test_build_reports_plan_errors_with_exit_code_one(self, tmp_path: Path) -> None:
        text, found = self.write_inputs(tmp_path, [])
        assert aw.main(["build", str(text), str(found), "--out", str(tmp_path / "o"), "--every", "4"]) == 1
