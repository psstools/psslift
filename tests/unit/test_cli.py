"""The CLI: every subcommand is registered with its flags, and one whose
step has not landed exits 2 rather than pretending to work (``uvm`` is
tested end to end in test_cli_uvm.py)."""

import subprocess
import sys
from pathlib import Path

import pytest

from psslift import cli

ROOT = Path(__file__).resolve().parents[2]
SUBCOMMANDS = ["uvm", "observe", "explore"]


def test_top_level_help_lists_every_subcommand(capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["--help"])
    assert e.value.code == 0
    out = capsys.readouterr().out
    for name in SUBCOMMANDS:
        assert name in out


@pytest.mark.parametrize("name", SUBCOMMANDS)
def test_subcommand_help(name, capsys):
    with pytest.raises(SystemExit) as e:
        cli.main([name, "--help"])
    assert e.value.code == 0
    out = capsys.readouterr().out
    assert "--uvm" in out and "-f" in out


@pytest.mark.parametrize("name", ["observe", "explore"])
def test_unbuilt_subcommand_exits_2(name, capsys):
    assert cli.main([name]) == cli.NOT_IMPLEMENTED
    assert "not implemented" in capsys.readouterr().err


def test_no_subcommand_prints_help_and_exits_2(capsys):
    assert cli.main([]) == cli.NOT_IMPLEMENTED
    assert "uvm" in capsys.readouterr().out


def test_python_dash_m_runs_the_cli():
    r = subprocess.run([sys.executable, "-m", "psslift", "--version"],
                       capture_output=True, text=True,
                       env={"PYTHONPATH": str(ROOT / "src")})
    assert r.returncode == 0 and r.stdout.startswith("psslift ")
