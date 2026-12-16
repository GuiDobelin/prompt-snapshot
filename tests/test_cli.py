import pytest

import prompt_snapshot
from prompt_snapshot import __version__
from prompt_snapshot.cli import main


def test_version_flag(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_runs_without_arguments():
    assert main([]) == 0


def test_help_shows_description(capsys):
    with pytest.raises(SystemExit):
        main(["--help"])
    out = capsys.readouterr().out
    assert "prompt-snapshot" in out
    assert prompt_snapshot.__doc__.split()[0] in out
