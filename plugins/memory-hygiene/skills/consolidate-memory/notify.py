#!/usr/bin/env python3
"""Send stdin to the operator DM through the tenant notify command in $CONSOLIDATE_MEMORY_NOTIFY.

The value is a command line, split with shlex and run without a shell, so a tenant can
name a poster with its argument, such as `/home/me/.local/bin/post-to-operator me`.
Exits 1, with the reason on stderr, when the value is unset or does not parse, the
program cannot run, or it exits non-zero.
"""

import os
import shlex
import subprocess
import sys

ENV_NAME = "CONSOLIDATE_MEMORY_NOTIFY"


def fail(reason: str) -> int:
    print(f"consolidate-memory notify: {reason}", file=sys.stderr)
    return 1


def main() -> int:
    try:
        argv = shlex.split(os.environ.get(ENV_NAME, ""))
    except ValueError as error:
        return fail(f"{ENV_NAME} does not parse as a command line: {error}")
    if not argv:
        return fail(f"{ENV_NAME} is unset or empty")
    try:
        done = subprocess.run(argv, stdin=sys.stdin, check=False)
    except OSError as error:
        return fail(f"the notify command {argv[0]!r} could not run: {error}")
    if done.returncode:
        return fail(f"the notify command exited {done.returncode}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
