"""Recurrent state is double-buffered (upstream #39534): the model never writes next_state over the state it reads."""
import numpy as np

from openpilot.selfdrive.modeld.generic_model_runtime import GenericModelRuntime
from openpilot.selfdrive.modeld.local_gpu_warp import LocalWarpRuntime


class Buf:
  def __init__(self, name):
    self.name = name

  def __repr__(self):
    return self.name


class Out:
  def numpy(self):
    return np.zeros(4, np.float32)


def make(cls):
  rt = cls.__new__(cls)
  rt.state_pairs = {'state_a': 'next_state_a', 'state_b': 'next_state_b'}
  rt.queues = {'state_a': Buf('a0'), 'state_b': Buf('b0'), 'desire': Buf('desire')}
  rt.outputs = {'outputs': Buf('outputs'), 'next_state_a': Buf('a1'), 'next_state_b': Buf('b1')}
  rt.calls = []

  def run_model(output_buffers, **inputs):
    rt.calls.append({name: (inputs[name], output_buffers[next_name]) for name, next_name in rt.state_pairs.items()})
  rt.run_model = run_model
  rt.copy_inputs = lambda: None
  rt.copy_outputs = Out
  rt.run_warp = lambda **kwargs: Buf('new_img')
  rt.frames = rt.transforms = None
  # LocalWarpRuntime.run prepares images on the host first.
  rt.prepare_images = lambda: np.zeros(4, np.uint8)
  rt.frames_offset = 4
  rt.compact = np.zeros(8, np.uint8)
  rt.raw = np.zeros(8, np.uint8)
  return rt


def check_alternates(rt):
  for _ in range(4):
    rt.run()
  for call in rt.calls:
    for read, written in call.values():
      assert read is not written
  # each call reads exactly what the previous call wrote
  for previous, current in zip(rt.calls, rt.calls[1:], strict=False):
    for name in rt.state_pairs:
      assert current[name][0] is previous[name][1]
      assert current[name][1] is previous[name][0]
  # inputs that are not recurrent state stay where they are
  assert rt.queues['desire'].name == 'desire'
  assert rt.outputs['outputs'].name == 'outputs'


def test_amd_warp_runtime_swaps_state_after_each_call():
  check_alternates(make(GenericModelRuntime))


def test_local_warp_runtime_swaps_state_after_each_call():
  check_alternates(make(LocalWarpRuntime))


def test_a_failed_call_does_not_advance_state():
  rt = make(GenericModelRuntime)

  def broken(**kwargs):
    raise RuntimeError('usb timeout')
  rt.run_model = broken
  def state(): return [(rt.queues[name], rt.outputs[next_name]) for name, next_name in rt.state_pairs.items()]
  before = state()
  try:
    rt.run()
  except RuntimeError:
    pass
  assert state() == before
