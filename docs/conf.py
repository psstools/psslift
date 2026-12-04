# Configuration file for the Sphinx documentation builder.

import os
import sys

project = 'psslift'
copyright = '2026, Matthew Ballance'
author = 'Matthew Ballance'

project_dir = os.path.dirname(
    os.path.dirname(
        os.path.abspath(__file__)))

sys.path.insert(0, os.path.join(project_dir, "src"))

# myst_parser: the user pages are Markdown (pssc does not enable it, so its
# .md pages are not built; psslift's are).
extensions = ['myst_parser']
source_suffix = {'.rst': 'restructuredtext', '.md': 'markdown'}
myst_heading_anchors = 3
# No Pygments lexer for PSS; its blocks render unhighlighted.
suppress_warnings = ['misc.highlighting_failure']

templates_path = ['_templates']
exclude_patterns = ['_build', 'Thumbs.db', '.DS_Store']

html_theme = 'alabaster'
html_static_path = []
