#!/usr/bin/env python3
"""Launch the EDA Sentinel MCP server from a checkout without installing.

Prefer ``python -m eda_sentinel.mcp_server``.  This shim exists for MCP clients
that can only launch a script path.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from eda_sentinel.mcp_server import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
