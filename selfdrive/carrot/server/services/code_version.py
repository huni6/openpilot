"""Which commit the running Carrot Web server was loaded from, and which commit is on disk now.

A git pull (Carrot Web's button, automatic update or SSH) replaces the files but does not
restart this server, so until the device reboots the new page would talk to the old server
code: settings and tools stay stuck on their loading placeholders. The main page compares
these two values (index.html, carrotStaleServerGuard) and asks for a reboot instead.
"""
from __future__ import annotations

import os
import subprocess

GIT_TIMEOUT_SECONDS = 3.0
_CODE_DIR = os.path.dirname(os.path.realpath(__file__))


def read_repo_head(path: str = _CODE_DIR) -> str:
  """The checkout's HEAD commit, or "" when it cannot be read (no git, not a checkout)."""
  try:
    result = subprocess.run(
      ["git", "-C", path, "rev-parse", "--verify", "HEAD"],
      capture_output=True, text=True, timeout=GIT_TIMEOUT_SECONDS,
    )
  except (OSError, subprocess.SubprocessError):
    return ""
  return result.stdout.strip() if result.returncode == 0 else ""


# Read once, when this module is imported. manager pre-imports carrot_server at boot and forks
# it from those modules (a later restart without a reboot reuses them too), so this is the
# commit of the code the server is actually running.
LOADED_HEAD = read_repo_head()
