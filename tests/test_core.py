import dataclasses
import os
import stat
from pathlib import Path

import pytest

from prompt_snapshot import (
    ISO_DATE,
    ISO_DATETIME,
    UUID,
    Outcome,
    SnapshotError,
    SnapshotMismatch,
    SnapshotMissing,
    SnapshotStore,
    estimate_tokens,
    format_diff,
    safe_name,
    scrub,
    serialize,
    validate_name,
)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("PROMPT_SNAPSHOT_UPDATE", raising=False)


# ---------------------------------------------------------------- serialize


def test_string_is_kept_verbatim():
    assert serialize("Hello\n  world  ") == "Hello\n  world  "


def test_crlf_is_normalized():
    assert serialize("a\r\nb\r\n") == "a\nb\n"


def test_message_list_becomes_sections():
    text = serialize(
        [
            {"role": "user", "content": "What is RAG?"},
            {"role": "assistant", "content": "Retrieval-augmented generation."},
        ]
    )
    assert text == (
        "--- messages[0] user ---\nWhat is RAG?\n\n"
        "--- messages[1] assistant ---\nRetrieval-augmented generation.\n"
    )


def test_request_puts_system_and_messages_first_then_sorted_keys():
    text = serialize(
        {
            "temperature": 0,
            "model": "claude-opus-5-5",
            "messages": [{"role": "user", "content": "Hi"}],
            "system": "Be brief.",
            "tools": [{"name": "search", "input_schema": {"type": "object"}}],
        }
    )
    titles = [line for line in text.splitlines() if line.startswith("--- ")]
    assert titles == [
        "--- system ---",
        "--- messages[0] user ---",
        "--- model ---",
        "--- temperature ---",
        "--- tools ---",
    ]
    assert "--- model ---\nclaude-opus-5-5\n" in text
    assert '"input_schema": {\n' in text


def test_text_blocks_are_readable_and_other_blocks_are_json():
    text = serialize(
        [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "Line one\nLine two"},
                    {"type": "image", "source": {"type": "url", "url": "https://x/y.png"}},
                ],
            }
        ]
    )
    assert "Line one\nLine two\n\n{\n" in text
    assert '"type": "image"' in text


def test_text_block_with_extra_keys_keeps_them():
    text = serialize(
        [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "doc", "cache_control": {"type": "ephemeral"}}
                ],
            }
        ]
    )
    assert "cache_control" in text


def test_extra_message_keys_are_kept():
    text = serialize([{"role": "tool", "content": "42", "tool_call_id": "c1"}])
    assert '"tool_call_id": "c1"' in text


def test_system_as_block_list():
    text = serialize({"system": [{"type": "text", "text": "You cite sources."}], "messages": []})
    assert text.startswith("--- system ---\nYou cite sources.\n")
    # an empty message list is not a list of messages: rendered as JSON
    assert "--- messages ---\n[]" in text


def test_plain_dict_is_sorted_json():
    assert serialize({"b": 1, "a": "é"}) == '{\n  "a": "é",\n  "b": 1\n}'


def test_dataclass_and_pydantic_like_objects():
    @dataclasses.dataclass
    class Prompt:
        system: str
        k: int

    class Model:
        def model_dump(self, mode="python"):
            return {"x": mode}

    assert serialize(Prompt("s", 3)) == '{\n  "k": 3,\n  "system": "s"\n}'
    assert serialize(Model()) == '{\n  "x": "json"\n}'
    assert '"m": {\n    "x": "json"' in serialize({"m": Model()})


def test_unserializable_value_raises_type_error():
    with pytest.raises(TypeError, match="object"):
        serialize({"x": object()})


def test_sets_are_sorted():
    assert serialize({"tags": {"b", "a"}}) == '{\n  "tags": [\n    "a",\n    "b"\n  ]\n}'


# ---------------------------------------------------------------- helpers


def test_scrubbers():
    text = "id=123e4567-e89b-12d3-a456-426614174000 at 2026-12-16T09:00:00Z on 2026-12-16"
    assert scrub(text, [UUID, ISO_DATETIME, ISO_DATE]) == "id=<uuid> at <datetime> on <date>"
    assert scrub("abc", [str.upper, (r"B", "-")]) == "A-C"


def test_estimate_tokens():
    assert estimate_tokens("") == 0
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("abcde") == 2


@pytest.mark.parametrize("name", ["system", "rag.answer-v2", "a_b", "0"])
def test_valid_names(name):
    assert validate_name(name) == name


@pytest.mark.parametrize("name", ["", "../x", "a/b", ".hidden", "a.", "with space", "é", "x" * 121])
def test_invalid_names(name):
    with pytest.raises(ValueError):
        validate_name(name)


def test_safe_name_keeps_valid_and_disambiguates_others():
    assert safe_name("test_prompt") == "test_prompt"
    a, b = safe_name("test_x[a b]"), safe_name("test_x[a_b]")
    assert a != b
    assert a.startswith("test_x_a_b-")
    validate_name(a)
    validate_name(safe_name("[]"))
    assert len(safe_name("é" * 500)) <= 120


def test_format_diff_shows_trailing_whitespace_and_missing_newline():
    diff = format_diff("a\nb\n", "a\nb  \nc")
    assert "-b\n" in diff
    assert "+b··\n" in diff
    assert "+c\n\\ No newline at end of file\n" in diff


# ---------------------------------------------------------------- store


def test_first_run_creates_then_matches(tmp_path):
    store = SnapshotStore(tmp_path / "snaps")
    assert store.assert_match("Hello", "greeting") is Outcome.CREATED
    assert (tmp_path / "snaps" / "greeting.txt").read_text() == "Hello"
    assert store.assert_match("Hello", "greeting") is Outcome.MATCHED
    assert store.results == [("greeting", Outcome.CREATED), ("greeting", Outcome.MATCHED)]


def test_mismatch_raises_with_diff_and_token_delta(tmp_path):
    store = SnapshotStore(tmp_path)
    store.assert_match("You are helpful.\nAnswer briefly.\n", "system")
    with pytest.raises(SnapshotMismatch) as exc:
        store.assert_match("You are helpful.\nAnswer in detail, citing sources.\n", "system")
    message = str(exc.value)
    assert "-Answer briefly." in message
    assert "+Answer in detail, citing sources." in message
    assert "~9 -> ~13 tokens (+4)" in message
    assert "PROMPT_SNAPSHOT_UPDATE=1" in message
    assert isinstance(exc.value, AssertionError)
    assert exc.value.expected.endswith("briefly.\n")
    # the snapshot is left untouched
    assert (tmp_path / "system.txt").read_text().endswith("briefly.\n")


def test_update_overwrites(tmp_path):
    SnapshotStore(tmp_path).assert_match("old", "p")
    assert SnapshotStore(tmp_path, update=True).assert_match("new", "p") is Outcome.UPDATED
    assert (tmp_path / "p.txt").read_text() == "new"


def test_update_from_env(tmp_path, monkeypatch):
    SnapshotStore(tmp_path).assert_match("old", "p")
    monkeypatch.setenv("PROMPT_SNAPSHOT_UPDATE", "1")
    assert SnapshotStore(tmp_path).assert_match("new", "p") is Outcome.UPDATED


def test_missing_snapshot_fails_on_ci(tmp_path, monkeypatch):
    monkeypatch.setenv("CI", "true")
    with pytest.raises(SnapshotMissing, match="does not exist"):
        SnapshotStore(tmp_path).assert_match("x", "p")
    assert not (tmp_path / "p.txt").exists()
    # explicit update still creates it
    assert SnapshotStore(tmp_path, update=True).assert_match("x", "p") is Outcome.CREATED


@pytest.mark.parametrize("value", ["0", "false", "no", ""])
def test_ci_falsy_values(tmp_path, monkeypatch, value):
    monkeypatch.setenv("CI", value)
    assert SnapshotStore(tmp_path).assert_match("x", "p") is Outcome.CREATED


def test_crlf_snapshot_file_matches(tmp_path):
    (tmp_path / "p.txt").write_bytes(b"line1\r\nline2\r\n")
    assert SnapshotStore(tmp_path).assert_match("line1\nline2\n", "p") is Outcome.MATCHED


def test_bare_cr_is_preserved(tmp_path):
    store = SnapshotStore(tmp_path)
    store.assert_match("a\rb", "p")
    assert (tmp_path / "p.txt").read_bytes() == b"a\rb"
    assert store.assert_match("a\rb", "p") is Outcome.MATCHED


def test_scrubbers_are_applied_before_comparing(tmp_path):
    store = SnapshotStore(tmp_path, scrubbers=[ISO_DATE])
    store.assert_match("Today is 2026-12-16.", "p")
    assert store.assert_match("Today is 2026-12-17.", "p") is Outcome.MATCHED
    assert (tmp_path / "p.txt").read_text() == "Today is <date>."
    assert (
        store.assert_match("Today is 2026-12-17. 4", "q", scrubbers=[(r"\d", "N")])
        is Outcome.CREATED
    )
    assert (tmp_path / "q.txt").read_text() == "Today is <date>. N"


def test_invalid_name_never_touches_disk(tmp_path):
    with pytest.raises(ValueError):
        SnapshotStore(tmp_path / "s").assert_match("x", "../escape")
    assert not (tmp_path / "escape.txt").exists()


def test_written_file_respects_umask(tmp_path):
    SnapshotStore(tmp_path).assert_match("x", "p")
    mode = stat.S_IMODE((tmp_path / "p.txt").stat().st_mode)
    mask = os.umask(0)
    os.umask(mask)
    assert mode == 0o666 & ~mask
    assert [p.name for p in Path(tmp_path).iterdir()] == ["p.txt"]


def test_unicode_round_trip(tmp_path):
    store = SnapshotStore(tmp_path)
    store.assert_match("Résumé — 日本語", "p")
    assert store.assert_match("Résumé — 日本語", "p") is Outcome.MATCHED


def test_datetime_followed_by_letters_is_scrubbed_whole():
    assert scrub("at 2026-12-16T09:00:00Zabc", [ISO_DATETIME]) == "at <datetime>abc"


def test_request_with_mixed_key_types():
    text = serialize({"system": "s", 1: "one", "b": 2})
    assert "--- 1 ---\none\n" in text
    assert "--- b ---\n2\n" in text


def test_non_utf8_snapshot_reports_the_path(tmp_path):
    (tmp_path / "p.txt").write_bytes("Résumé".encode("latin-1"))
    with pytest.raises(SnapshotError, match=r"p\.txt is not valid UTF-8"):
        SnapshotStore(tmp_path).assert_match("Résumé", "p")


def test_write_does_not_change_the_process_umask(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(os, "umask", lambda mask: calls.append(mask) or 0o022)
    SnapshotStore(tmp_path).assert_match("x", "p")
    assert calls == []


def test_mismatch_path_is_relative_to_the_working_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    store = SnapshotStore(tmp_path / "snaps")
    store.assert_match("a", "p")
    with pytest.raises(SnapshotMismatch, match=r"changed \(snaps/p\.txt\)"):
        store.assert_match("b", "p")
