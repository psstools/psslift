"""``psslift uvm`` on examples/dpram matches the goldens under
tests/golden/examples/dpram, byte for byte below each file's header line.

flow.yaml names absolute paths: the example's and psslift's own are
replaced by ``<example>`` and ``<src>``, every other (the simulator's and
pssc's support files) by ``<dep>``. To regenerate after a deliberate
change, run this file with ``PSSLIFT_UPDATE_GOLDEN=1``."""
import os
import re
import subprocess
from pathlib import Path

import pytest

from psslift import cli
from psslift.lift import flow_writer

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "examples" / "dpram"
GOLDEN = ROOT / "tests" / "golden" / "examples" / "dpram"
COMP = "dpram_env_c"
UPDATE = os.environ.get("PSSLIFT_UPDATE_GOLDEN") == "1"


def _has_pssc() -> bool:
    try:
        flow_writer.pssc_paths()
    except (OSError, subprocess.CalledProcessError):
        return False
    return True


def _body(text: str) -> str:
    """*text* without its first (header) line."""
    return text.split("\n", 1)[1]


def _flow(text: str) -> str:
    """flow.yaml with its absolute paths made portable."""
    text = text.replace(str(EXAMPLE), "<example>")
    text = text.replace(str(ROOT / "src"), "<src>")
    return re.sub(r"(?<![\w/>}])/(?:[\w.+-]+/)*[\w.+-]+", "<dep>", text)


@pytest.fixture(scope="module")
def lifted(tmp_path_factory):
    out = tmp_path_factory.mktemp("dpram_golden")
    with pytest.MonkeyPatch.context() as mp:   # as the README runs it
        mp.chdir(EXAMPLE)
        rc = cli.main(["uvm", "-f", "dpram.f", "--env", "dpram_env",
                       "--top", "dpram_tb_top",
                       "--test-base", "dpram_tb_pkg::dpram_base_test",
                       "--test-import", "dpram_tb_pkg", "-o", str(out),
                       "--config", str(out / "none.toml")])
    assert rc == 0
    return out


def _check(out: Path, name: str, norm=lambda t: t):
    got = _body(norm((out / name).read_text()))
    gold = GOLDEN / name
    if UPDATE:
        gold.parent.mkdir(parents=True, exist_ok=True)
        mark = "#" if name.endswith(".yaml") else "//"
        gold.write_text(f"{mark} Golden for tests/unit/test_dpram_golden.py\n{got}")
    assert got == _body(gold.read_text()), f"{name} differs from {gold}"


@pytest.mark.parametrize("name", [f"{COMP}_lift.pss",
                                  f"{COMP}_lift_glue_pkg.sv",
                                  f"{COMP}_lift_test_pkg.sv",
                                  f"{COMP}_lift_test.svh"])
def test_output_matches_the_golden(lifted, name):
    _check(lifted, name)


@pytest.mark.skipif(not _has_pssc(), reason="pssc is not installed")
def test_flow_matches_the_golden(lifted):
    _check(lifted, "flow.yaml", _flow)
