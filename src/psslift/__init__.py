"""psslift: lift a UVM testbench into PSS.

Importing psslift must stay cheap: pyslang is imported only by
``psslift.frontend`` and ``psslift.model``, and only when a command needs it
(tests/unit/test_package_layout.py).
"""
from .__version__ import version as __version__

__all__ = ["__version__"]
