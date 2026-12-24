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
# The `pss` listings are highlighted by pygments-pss, which registers itself.

templates_path = ['_templates']
exclude_patterns = ['_build', 'Thumbs.db', '.DS_Store',
                    # Working documents: kept in the repo, not published.
                    'design', 'plan']

html_theme = 'furo'
html_baseurl = 'https://psstools.github.io/psslift/'
html_static_path = []
