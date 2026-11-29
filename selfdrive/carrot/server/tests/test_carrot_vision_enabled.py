"""This branch has no CarrotVisionEnabled setting: Carrot Web's availability check
reads it, and the server answers from DisableDM (2 starts webrtcd and the stream encoder)."""
import pytest

from openpilot.selfdrive.carrot.server.services import params as sparams


class FakeParams:
  def __init__(self, disable_dm):
    self.disable_dm = disable_dm

  def get_int(self, key, block=False):
    assert key == "DisableDM"
    if isinstance(self.disable_dm, Exception):
      raise self.disable_dm
    return self.disable_dm


@pytest.mark.parametrize("disable_dm, enabled", [(0, 0), (1, 0), (2, 1)])
def test_carrot_vision_follows_disable_dm(disable_dm, enabled):
  assert sparams._read_param_value(FakeParams(disable_dm), "CarrotVisionEnabled", None) == enabled


def test_an_unreadable_disable_dm_falls_back_to_the_default():
  assert sparams._read_param_value(FakeParams(RuntimeError("no params")), "CarrotVisionEnabled", 0) == 0


def test_the_bulk_read_the_drive_tab_uses_gets_the_same_answer(monkeypatch):
  monkeypatch.setattr(sparams, "HAS_PARAMS", True)
  monkeypatch.setattr(sparams, "Params", lambda: FakeParams(2))
  from openpilot.selfdrive.carrot.server.services import git_state
  monkeypatch.setattr(git_state, "read_custom_meta_value", lambda name: None)
  assert sparams.get_param_values(["CarrotVisionEnabled"], {})["CarrotVisionEnabled"] == 1
