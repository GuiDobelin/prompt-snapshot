import json
import subprocess
import sys

import pytest

import prompt_snapshot
from prompt_snapshot import __version__
from prompt_snapshot.cli import main


@pytest.fixture
def snaps(tmp_path):
    folder = tmp_path / "tests" / "__prompt_snapshots__" / "test_rag"
    folder.mkdir(parents=True)
    (folder / "short.txt").write_text("Answer briefly.\n")
    (folder / "long.txt").write_text("x" * 400)
    (folder / ".long.txt.abc.tmp").write_text("ignored")
    (folder / "notes.md").write_text("ignored")
    (tmp_path / "tests" / "unrelated.txt").write_text("not a snapshot")
    venv = tmp_path / ".venv" / "__prompt_snapshots__"
    venv.mkdir(parents=True)
    (venv / "vendored.txt").write_text("skipped")
    return tmp_path


def test_version_flag(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_command_is_required(capsys):
    with pytest.raises(SystemExit) as exc:
        main([])
    assert exc.value.code == 2


def test_help_shows_description(capsys):
    with pytest.raises(SystemExit):
        main(["--help"])
    out = capsys.readouterr().out
    assert "prompt-snapshot" in out
    assert prompt_snapshot.__doc__.split()[0] in out


def test_list_table(snaps, capsys, monkeypatch):
    monkeypatch.chdir(snaps)
    assert main(["list"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].split() == ["snapshot", "lines", "chars", "~tokens"]
    assert lines[1].split() == ["tests/__prompt_snapshots__/test_rag/long.txt", "1", "400", "100"]
    assert lines[2].split() == ["tests/__prompt_snapshots__/test_rag/short.txt", "1", "16", "4"]
    assert lines[3] == "2 snapshots, ~104 tokens in total"


def test_list_max_tokens_budget(snaps, capsys):
    assert main(["list", str(snaps), "--max-tokens", "50"]) == 1
    captured = capsys.readouterr()
    assert "long.txt" in captured.out and "over budget" in captured.out
    assert "1 snapshot is over --max-tokens 50" in captured.err
    assert main(["list", str(snaps), "--max-tokens", "100"]) == 0


def test_list_json(snaps, capsys):
    folder = snaps / "tests" / "__prompt_snapshots__"
    assert main(["list", str(folder), "--json", "--max-tokens", "10"]) == 1
    rows = json.loads(capsys.readouterr().out)
    assert [r["over_budget"] for r in rows] == [True, False]
    assert rows[1] == {
        "path": str(folder / "test_rag" / "short.txt"),
        "lines": 1,
        "chars": 16,
        "tokens": 4,
        "over_budget": False,
    }


def test_list_inside_a_snapshot_folder_and_explicit_files(snaps, capsys):
    folder = snaps / "tests" / "__prompt_snapshots__" / "test_rag"
    assert main(["list", str(folder), str(folder / "short.txt"), "--json"]) == 0
    assert len(json.loads(capsys.readouterr().out)) == 2


def test_list_nothing_found(tmp_path, capsys):
    assert main(["list", str(tmp_path)]) == 0
    assert "no prompt snapshots found" in capsys.readouterr().err


def test_list_missing_path(tmp_path, capsys):
    assert main(["list", str(tmp_path / "nope")]) == 2
    assert "no such file or directory" in capsys.readouterr().err


def test_list_negative_budget_rejected(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["list", "--max-tokens", "-1"])
    assert exc.value.code == 2
    assert "must be >= 0" in capsys.readouterr().err


def test_diff(tmp_path, capsys):
    old, new = tmp_path / "old.txt", tmp_path / "new.txt"
    old.write_text("You are helpful.\nAnswer briefly.\n")
    new.write_text("You are helpful.\nAnswer in detail, citing sources.\n")
    assert main(["diff", str(old), str(new)]) == 1
    out = capsys.readouterr().out
    assert out.startswith("~9 -> ~13 tokens (+4), 33 -> 51 chars\n")
    assert "-Answer briefly.\n+Answer in detail, citing sources.\n" in out
    assert main(["diff", str(old), str(old)]) == 0
    assert capsys.readouterr().out == "no differences\n"


def test_diff_unreadable_files(tmp_path, capsys):
    bad = tmp_path / "bad.txt"
    bad.write_bytes(b"\xff\xfe\xfa")
    assert main(["diff", str(bad), str(bad)]) == 2
    assert "not valid UTF-8" in capsys.readouterr().err
    assert main(["diff", str(tmp_path / "a"), str(bad)]) == 2
    assert "No such file or directory" in capsys.readouterr().err


def test_cli_does_not_import_pytest():
    code = "import sys, prompt_snapshot.cli; print('pytest' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False"
