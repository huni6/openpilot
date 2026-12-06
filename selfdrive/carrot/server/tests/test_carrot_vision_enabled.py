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


class StrictParams:
  """Like the device's native Params: unknown keys raise instead of reading 0."""
  def __init__(self, values):
    self.values = values

  def _value(self, key):
    if key not in self.values:
      raise KeyError(key)
    return self.values[key]

  def get_int(self, key, block=False):
    return int(self._value(key))

  def get_bool(self, key, block=False):
    return bool(self._value(key))


@pytest.mark.parametrize("disable_dm, enabled", [(0, 0), (2, 1)])
def test_the_camera_test_status_agrees_with_the_bulk_read(monkeypatch, disable_dm, enabled):
  from openpilot.selfdrive.carrot.server.services import vision_test
  monkeypatch.setattr(vision_test, "_params", lambda: StrictParams({"DisableDM": disable_dm, "IsOffroad": False, "IsOnroad": True}))
  assert vision_test._device_state() == {"carrot_vision_enabled": enabled, "is_offroad": False, "is_onroad": True}


def test_one_unreadable_value_does_not_blank_the_others(monkeypatch):
  from openpilot.selfdrive.carrot.server.services import vision_test
  monkeypatch.setattr(vision_test, "_params", lambda: StrictParams({"IsOffroad": True, "IsOnroad": False}))
  assert vision_test._device_state() == {"carrot_vision_enabled": None, "is_offroad": True, "is_onroad": False}
