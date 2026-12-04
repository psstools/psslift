"""The declared pyslang floor covers every pyslang API psslift calls.

Adapted from pssc's test of the same name. An install that resolves from PyPI
takes the floor at its word, so `API_INTRODUCED` names each pyslang API
psslift calls with the release it first shipped in; add a row when psslift
starts calling a new one.
"""
import re
import tomllib
from pathlib import Path

import pytest

PYPROJECT = Path(__file__).resolve().parents[2] / "pyproject.toml"

#: pyslang API -> the first release psslift is known to work with.
API_INTRODUCED = {
    # psslift.frontend (design §4; plan §2.1): filelists through slang's own
    # driver, and the Compilation and SourceManager it builds.
    "driver.Driver.addStandardArgs": (12, 1),
    "driver.Driver.parseCommandLine": (12, 1),
    "driver.Driver.processOptions": (12, 1),
    "driver.Driver.parseAllSources": (12, 1),
    "driver.Driver.createCompilation": (12, 1),
    "driver.Driver.reportCompilation": (12, 1),
    "driver.Driver.sourceManager": (12, 1),
}


def _floor(dist: str):
    deps = tomllib.loads(PYPROJECT.read_text())["project"]["dependencies"]
    for d in deps:
        m = re.fullmatch(rf"{dist}\s*>=\s*(\d+)\.(\d+)(?:\.\d+)?(?:\s*,\s*<\s*\d+)?",
                         d.strip())
        if m:
            return int(m.group(1)), int(m.group(2))
    raise AssertionError(f"no '{dist}>=' floor in {PYPROJECT}")


@pytest.mark.parametrize("api,introduced", sorted(API_INTRODUCED.items()))
def test_the_pyslang_floor_carries_the_api(api, introduced):
    assert _floor("pyslang") >= introduced, (
        f"psslift calls pyslang {api}, first in "
        f"{'.'.join(map(str, introduced))}; raise the floor in pyproject.toml")


@pytest.mark.parametrize("api", sorted(API_INTRODUCED))
def test_the_api_exists_in_the_installed_pyslang(api):
    obj = pytest.importorskip("pyslang")
    for part in api.split("."):
        obj = getattr(obj, part)


def test_pssparser_has_a_floor():
    assert _floor("pssparser") >= (3, 6)
