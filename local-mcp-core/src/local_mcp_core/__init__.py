"""Core package of the local MCP server template.

Keep this module free of `mcp` imports: it runs before `__main__` can prepare the interpreter.
"""

from .config import data_dir, settings

__all__ = ["data_dir", "settings"]
