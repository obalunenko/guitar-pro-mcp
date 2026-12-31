"""Keep diagnostics on stderr for stdio clients."""
import builtins
import functools
import sys

from src.run_mcp_server import main

if __name__ == "__main__":
    builtins.print = functools.partial(print, file=sys.stderr)
    main()
