"""Plan §12 X1: the dual-port RAM example's two source lists agree.
dv-flow takes no filelist, so flow.yaml's ``bench`` FileSet lists the files
dpram.f names; psslift lifts from dpram.f and the native build from
``bench``, so a file added to one and not the other would make the lifted
and native benches differ."""
from pathlib import Path

import yaml

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "dpram"


def _filelist():
    """(files, incdirs) of dpram.f, in order."""
    files, incdirs = [], []
    for line in (EXAMPLE / "dpram.f").read_text().splitlines():
        line = line.split("//")[0].strip()
        if line.startswith("+incdir+"):
            incdirs += [d for d in line[len("+incdir+"):].split("+") if d]
        elif line:
            files.append(line)
    return files, incdirs


def test_flow_bench_lists_the_filelist_in_order():
    flow = yaml.safe_load((EXAMPLE / "flow.yaml").read_text())
    bench = next(t for t in flow["package"]["tasks"] if t["name"] == "bench")
    files, incdirs = _filelist()
    assert files, "dpram.f names no files"
    assert bench["with"]["include"] == files
    assert bench["with"]["incdirs"] == incdirs
    for f in files:
        assert (EXAMPLE / f).is_file(), f
