"""The main page learns which commit the server runs and which is on disk (stale-server guard)."""
from __future__ import annotations

import asyncio
import json
import re
import subprocess

from aiohttp.test_utils import make_mocked_request

from openpilot.selfdrive.carrot.server.features import static
from openpilot.selfdrive.carrot.server.services import code_version


def _git(path, *args):
  return subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True, text=True).stdout.strip()


def test_read_repo_head_reads_the_checkout_commit(tmp_path):
  _git(tmp_path, "init", "-q")
  _git(tmp_path, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "x")
  (tmp_path / "sub").mkdir()
  assert code_version.read_repo_head(str(tmp_path / "sub")) == _git(tmp_path, "rev-parse", "HEAD")


def test_read_repo_head_is_empty_outside_a_checkout(tmp_path):
  assert code_version.read_repo_head(str(tmp_path)) == ""


def test_index_bootstrap_carries_running_and_disk_commits(monkeypatch):
  async def loaded():
    return "<!doctype html><html><head><title>t</title></head><body></body></html>", False

  monkeypatch.setattr(static, "_load_index_after_update", loaded)
  monkeypatch.setattr(code_version, "LOADED_HEAD", "running123")
  monkeypatch.setattr(code_version, "read_repo_head", lambda path=None: "disk456")
  response = asyncio.run(static.handle_index(make_mocked_request("GET", "/")))
  payload = re.search(r"window.__CARROT_BOOTSTRAP__ = (.*?);</script>", response.text).group(1)
  bootstrap = json.loads(payload)
  assert bootstrap["codeHead"] == "running123"
  assert bootstrap["diskHead"] == "disk456"
