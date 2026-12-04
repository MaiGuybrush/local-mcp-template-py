"""Core package of the local MCP server template.

Keep this module free of `mcp` imports: it runs before the interpreter is prepared below.
"""

import os
import site
import sys

from .config import data_dir, settings

__all__ = ["data_dir", "settings"]

# The embeddable runtime of a version package runs without `import site`, so .pth files are not
# processed, and pywin32 (which `mcp` imports) needs its own. A venv has them processed already.
if sys.flags.no_site:
    site.addsitedir(os.path.join(sys.prefix, "Lib", "site-packages"))
