"""What the installed app starts: picks a copy of Hunter's code (versions.py) and runs it.

Nothing of Hunter is imported here by name, or the build would freeze it into the shell
and updates would change nothing.
"""
import importlib
import os
import sys

import versions


def main() -> int:
    versions.RUNNING = versions.choose()
    here = os.path.dirname(os.path.abspath(__file__))
    if versions.RUNNING != versions.BUILTIN:        # run from the code: don't fill gaps from this folder
        sys.path[:] = [p for p in sys.path if getattr(sys, "frozen", False) or os.path.abspath(p or ".") != here]
    sys.path.insert(0, str(versions.RUNNING))
    try:
        return importlib.import_module("desktop").main()
    except Exception:
        if not versions.failed():
            raise
        versions.relaunch()
        return 1


if __name__ == "__main__":
    code = main()
    sys.stdout and sys.stdout.flush()
    os._exit(code)      # the server's threads would hold the process open
