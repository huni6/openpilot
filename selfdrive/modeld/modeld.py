#!/usr/bin/env python3
import os
os.environ['GMMU'] = '0' # for usbgpu fast loading, noop for qcom
from tinygrad.tensor import Tensor
import time
import threading
import pickle
import signal
import numpy as np
import cereal.messaging as messaging
from cereal import car, log
from cereal.messaging import PubMaster, SubMaster
from msgq.visionipc import VisionIpcClient, VisionStreamType, VisionBuf
from opendbc.car.car_helpers import get_demo_car_params
from openpilot.common.swaglog import cloudlog
from openpilot.common.params import Params
from openpilot.common.filter_simple import FirstOrderFilter
from openpilot.common.realtime import config_realtime_process, DT_MDL
from openpilot.common.transformations.camera import DEVICE_CAMERAS
from openpilot.system.camerad.cameras.nv12_info import get_nv12_info
from openpilot.common.transformations.model import get_warp_matrix
from openpilot.selfdrive.controls.lib.desire_helper import DesireHelper
from openpilot.selfdrive.controls.lib.drive_helpers import get_accel_from_plan, smooth_value, get_curvature_from_plan
from openpilot.selfdrive.modeld.parse_model_outputs import Parser
from openpilot.selfdrive.modeld.compile_modeld import make_input_queues, WARP_INPUTS, POLICY_INPUTS
from openpilot.selfdrive.modeld import compile_modeld_state
from openpilot.selfdrive.modeld import internal_model
from openpilot.selfdrive.modeld.fill_model_msg import fill_model_msg, fill_driving_model_data, fill_pose_msg, PublishState
from openpilot.common.file_chunker import read_file_chunked
from openpilot.selfdrive.modeld.constants import ModelConstants, Plan
from openpilot.selfdrive.modeld.helpers import (get_tg_input_devices, modeld_pkl_path, refresh_usbgpu_device_cache,
                                                usbgpu_compiled_path, usbgpu_pcie_not_ready, usbgpu_present,
                                                wait_for_usbgpu_present)
from openpilot.selfdrive.modeld.egpu_events import log_event

PROCESS_NAME = "selfdrive.modeld.modeld"
SEND_RAW_PRED = os.getenv('SEND_RAW_PRED')

LAT_SMOOTH_SECONDS = 0.0
LONG_SMOOTH_SECONDS = 0.3
MIN_LAT_CONTROL_SPEED = 0.3
USBGPU_MODEL_LOAD_TIMEOUT = 120
USBGPU_DISCOVERY_GRACE_SECONDS = 5.0
USBGPU_DISCOVERY_POLL_INTERVAL = 0.1
USBGPU_PRECOMPILED_INIT_ATTEMPTS = 2
USBGPU_INIT_RETRY_INTERVAL = 2.0
USBGPU_TMUX_ERROR_REASON = "egpu_error"


def queue_usbgpu_error_tmux(params: Params, context: str) -> bool:
  """Request one tmux capture without replacing another pending diagnostic."""
  try:
    pending_reason = params.get("CarrotException")
    if isinstance(pending_reason, bytes):
      pending_reason = pending_reason.decode("utf-8", errors="ignore")
    if pending_reason in (None, ""):
      params.put("CarrotException", USBGPU_TMUX_ERROR_REASON)
      cloudlog.warning(f"queued {USBGPU_TMUX_ERROR_REASON} tmux capture: {context}")
      return True
    if pending_reason == USBGPU_TMUX_ERROR_REASON:
      return True
    cloudlog.warning(f"did not replace pending CarrotException={pending_reason!r} with {USBGPU_TMUX_ERROR_REASON}: {context}")
  except Exception:
    cloudlog.exception(f"failed to queue {USBGPU_TMUX_ERROR_REASON} tmux capture: {context}")
  return False


def get_lat_smooth_seconds_dynamic(model_output: dict[str, np.ndarray],
                                   base_lat_smooth_seconds: float) -> tuple[float, float, float]:
  if base_lat_smooth_seconds <= 0.0:
    return 0.0, 0.0, 0.0

  try:
    y_std_1s = float(model_output['plan_stds'][0, 10, Plan.POSITION, 1])
  except Exception:
    y_std_1s = 0.0

  extra_smooth_seconds = float(np.interp(y_std_1s, [0.15, 0.25], [0.0, base_lat_smooth_seconds * 2]))

  dynamic_lat_smooth_seconds = float(np.clip(base_lat_smooth_seconds + extra_smooth_seconds, 0.0, 0.60))

  return dynamic_lat_smooth_seconds, y_std_1s, extra_smooth_seconds


def get_action_from_model(model_output: dict[str, np.ndarray], prev_action: log.ModelDataV2.Action,
                          lat_action_t: float, long_action_t: float, v_ego: float, lat_smooth_seconds: float, vEgoStopping: float) -> log.ModelDataV2.Action:
  plan = model_output['plan'][0]
  desired_accel, should_stop, _, desired_velocity_now = get_accel_from_plan(plan[:,Plan.VELOCITY][:,0],
                                                   plan[:,Plan.ACCELERATION][:,0],
                                                   ModelConstants.T_IDXS,
                                                   action_t=long_action_t,
                                                   vEgoStopping=vEgoStopping)
  if 'action' not in model_output:
    #plan = model_output['plan'][0]
    #desired_accel, should_stop = get_accel_from_plan(plan[:,Plan.VELOCITY][:,0],
    #                                                 plan[:,Plan.ACCELERATION][:,0],
    #                                                 ModelConstants.T_IDXS,
    #                                                 action_t=long_action_t)
    desired_curvature = get_curvature_from_plan(plan[:,Plan.T_FROM_CURRENT_EULER][:,2],
                                                plan[:,Plan.ORIENTATION_RATE][:,2],
                                                ModelConstants.T_IDXS,
                                                v_ego,
                                                lat_action_t)
  else:
    desired_accel = model_output['action'][0,1]
    desired_curvature = model_output['action'][0,0] / (max(1.0, v_ego))**2
    #should_stop = (v_ego < 0.3 and desired_accel < 0.1)
  desired_accel = smooth_value(desired_accel, prev_action.desiredAcceleration, LONG_SMOOTH_SECONDS)
  desired_velocity_now = smooth_value(desired_velocity_now, prev_action.desiredVelocity, LONG_SMOOTH_SECONDS)

  if v_ego > MIN_LAT_CONTROL_SPEED:
    desired_curvature = smooth_value(desired_curvature, prev_action.desiredCurvature, lat_smooth_seconds)
  else:
    desired_curvature = prev_action.desiredCurvature

  return log.ModelDataV2.Action(desiredCurvature=float(desired_curvature),
                                desiredAcceleration=float(desired_accel),
                                shouldStop=bool(should_stop),
                                desiredVelocity=float(desired_velocity_now))

class FrameMeta:
  frame_id: int = 0
  timestamp_sof: int = 0
  timestamp_eof: int = 0

  def __init__(self, vipc=None):
    if vipc is not None:
      self.frame_id, self.timestamp_sof, self.timestamp_eof = vipc.frame_id, vipc.timestamp_sof, vipc.timestamp_eof


class ModelState:
  prev_desire: np.ndarray  # for tracking the rising edge of the pulse

  def __init__(self, cam_w: int, cam_h: int, usbgpu: bool, pkl_path=None, *, check_finite: bool = False):
    input_devices = get_tg_input_devices(PROCESS_NAME, usbgpu)
    self.WARP_DEV, self.QUEUE_DEV = input_devices['WARP_DEV'], input_devices['QUEUE_DEV']
    jits = pickle.loads(read_file_chunked(pkl_path or modeld_pkl_path(usbgpu)))
    metadata = jits['metadata']
    self.input_shapes = metadata['input_shapes']
    # a model selected in carrot web may keep its history queues inside the ONNX (compile_modeld_state.py)
    self.state_model = compile_modeld_state.is_state_model(self.input_shapes)
    # camera roles: buffers and transforms are passed per camera, whatever the model names its image inputs
    self.vision_input_names = ['img', 'big_img'] if self.state_model else [k for k in self.input_shapes if 'img' in k]
    self.output_slices = metadata['output_slices']

    self.prev_desire = np.zeros(ModelConstants.DESIRE_LEN, dtype=np.float32)
    self.usbgpu = usbgpu
    # a user-selected internal model is not the stock artifact: a non-finite output stops it (internal_model.py)
    self.check_finite = check_finite
    # The internal standby warmup temporarily clears this optional observer.
    self.signal_shadow = None

    self.frame_skip = ModelConstants.MODEL_RUN_FREQ // ModelConstants.MODEL_CONTEXT_FREQ
    if self.state_model:
      state_dtypes = {k: np.dtype(v) for k, v in jits['state_dtypes'].items()}
      self.input_queues, self.npy = compile_modeld_state.make_state_input_queues(self.input_shapes, state_dtypes, device=self.QUEUE_DEV)
      self.warp_inputs, self.policy_inputs = compile_modeld_state.WARP_INPUTS, compile_modeld_state.policy_inputs(self.input_shapes)
    else:
      self.input_queues, self.npy = make_input_queues(self.input_shapes, self.frame_skip, device=self.QUEUE_DEV)
      self.warp_inputs, self.policy_inputs = WARP_INPUTS, POLICY_INPUTS
    self.full_frames: dict[str, Tensor] = {}
    self._blob_cache: dict[int, Tensor] = {}
    self.parser = Parser()
    self.frame_buf_params = {k: get_nv12_info(cam_w, cam_h) for k in ('img', 'big_img')}
    self.run_policy = jits['run_policy']
    self.warp_enqueue = jits[(cam_w,cam_h)]

  def slice_outputs(self, model_outputs: np.ndarray, output_slices: dict[str, slice]) -> dict[str, np.ndarray]:
    parsed_model_outputs = {k: model_outputs[np.newaxis, v] for k,v in output_slices.items()}
    return parsed_model_outputs

  def reset(self):
    # Returning from a recovered external model must not reuse old local history.
    self.prev_desire[:] = 0
    for array in self.npy.values():
      array[:] = 0
    for name, tensor in self.input_queues.items():
      if name.endswith('_q'):
        tensor._buffer().copyin(memoryview(bytearray(tensor.numel() * tensor.dtype.itemsize)))

  def run(self, bufs: dict[str, VisionBuf], transforms: dict[str, np.ndarray],
          inputs: dict[str, np.ndarray], prepare_only: bool) -> dict[str, np.ndarray] | None:
    for key in bufs.keys():
      ptr = np.frombuffer(bufs[key].data, dtype=np.uint8).ctypes.data
      yuv_size = self.frame_buf_params[key][3]
      # There is a ringbuffer of imgs, just cache tensors pointing to all of them
      cache_key = (key, ptr)
      if cache_key not in self._blob_cache:
        self._blob_cache[cache_key] = Tensor.from_blob(ptr, (yuv_size,), dtype='uint8', device=self.WARP_DEV)
      self.full_frames[key] = self._blob_cache[cache_key]

    # Model decides when action is completed, so desire input is just a pulse triggered on rising edge
    inputs['desire_pulse'][0] = 0
    self.npy['desire'][:] = np.where(inputs['desire_pulse'] - self.prev_desire > .99, inputs['desire_pulse'], 0)
    self.prev_desire[:] = inputs['desire_pulse']
    self.npy['traffic_convention'][:] = inputs['traffic_convention']
    self.npy['action_t'][:] = inputs['action_t']
    self.npy['tfm'][:,:] = transforms['img'][:,:]
    self.npy['big_tfm'][:,:] = transforms['big_img'][:,:]

    warped = self.warp_enqueue(**{k: self.input_queues[k] for k in self.warp_inputs}, frame=self.full_frames['img'], big_frame=self.full_frames['big_img'])

    # The stock warp already pushed this frame into its image queue. A state model keeps every history (frames,
    # desire, features) inside the policy, so it runs the policy on every received frame, as upstream modeld does
    # since #38916; only publishing is skipped after dropped frames.
    if prepare_only and not self.state_model:
      return None

    # the stock warp also shifts the image queues and returns both sampled stacks; a state model's warp returns the
    # newest warped frames of both cameras, its history lives in the state buffers
    images = {'warped': warped} if self.state_model else dict(zip(('img', 'big_img'), warped, strict=True))
    outs, = self.run_policy(**{k: self.input_queues[k] for k in self.policy_inputs if k in self.input_queues}, **images)
    model_output = outs.numpy()[0]
    if self.check_finite and not np.all(np.isfinite(model_output)):
      raise RuntimeError("selected internal model output is not finite")
    if prepare_only:
      return None
    outputs_dict = self.parser.parse_outputs(self.slice_outputs(model_output, self.output_slices))
    if not self.state_model:  # a state model feeds its hidden state back inside the ONNX
      self.npy['prev_feat'][:] = model_output[self.output_slices['hidden_state']]

    if SEND_RAW_PRED:
      outputs_dict['raw_pred'] = model_output.copy()
    return outputs_dict


def create_internal_model(cam_w: int, cam_h: int, model_state=None):
  """The internal (comma GPU) model and the user selection it runs (None for the stock model).

  A model selected in carrot web replaces the stock one only when its artifact matches this build and camera; any
  problem keeps the stock model. With an eGPU model driving, this is the standby it falls back to.
  """
  model_state = model_state or ModelState
  selected = internal_model.select_for_modeld(cam_w, cam_h)
  if selected is not None:
    try:
      model = model_state(cam_w, cam_h, False, pkl_path=selected.pkl_path, check_finite=True)
      internal_model.mark_loaded(selected)
      cloudlog.warning("internal model selected: %s %s", selected.model.id, selected.model.sha256)
      return model, selected
    except Exception:
      cloudlog.exception("selected internal model %s failed to load; using the stock model", selected.model.id)
      internal_model.record_load_failure(selected)
  return model_state(cam_w, cam_h, False), None


def install_clean_stop_handler() -> None:
  """The manager stops modeld with SIGINT. Mark that stop as clean, also while the selected model is still loading,
  so only a crash (no mark) counts against it; then raise KeyboardInterrupt as the default handler does."""
  def stop_cleanly(signum, frame):
    internal_model.mark_clean_stop()
    signal.default_int_handler(signum, frame)
  signal.signal(signal.SIGINT, stop_cleanly)


def internal_model_running(model, small_model) -> bool:
  """Whether the internal model produces this output: run directly, or by a Jetlink wrapper that is not using the
  Jetson right now."""
  return model is small_model or (getattr(model, 'small', None) is small_model and not getattr(model, 'active', False))


def main(demo=False):
  cloudlog.warning("modeld init")

  params = Params()
  # Carrot eGPU: only a verified, installed precompiled artifact of this boot's
  # model selection is used (see big_model.py / precompiled_model.py).
  usbgpu_pkl_path = usbgpu_compiled_path()
  if usbgpu_pkl_path is not None and not (usbgpu_pkl_path.name == 'model.pkl' and (usbgpu_pkl_path.parent / 'installed.json').is_file()):
    cloudlog.warning(f"eGPU artifact {usbgpu_pkl_path} is not a precompiled package; using internal model")
    usbgpu_pkl_path = None
  _compiled = usbgpu_pkl_path is not None
  _hardware_seen = params.get_bool("UsbGpuHardwareSeen")
  _present = usbgpu_present()
  if not _present and _compiled and _hardware_seen:
    cloudlog.warning(f"eGPU USB not present at modeld start; waiting up to {USBGPU_DISCOVERY_GRACE_SECONDS:.1f}s for SuperSpeed enumeration")
    _present = wait_for_usbgpu_present(USBGPU_DISCOVERY_GRACE_SECONDS, USBGPU_DISCOVERY_POLL_INTERVAL)
    cloudlog.warning("eGPU USB enumerated during startup grace period" if _present else
                     "eGPU USB still absent after startup grace period; using internal model")
  _startup_failed = params.get_bool("UsbGpuStartupFailed")
  USBGPU = _present and _compiled and not _startup_failed
  cloudlog.warning(f"usbgpu present: {_present}, compiled: {_compiled}, startup_failed: {_startup_failed}, requested: {USBGPU}")
  params.put_bool("UsbGpuPresent", _present)
  if _present or _compiled:
    params.put_bool("UsbGpuHardwareSeen", True)
  params.put_bool("UsbGpuCompiled", _compiled)
  params.put_bool("UsbGpuLoading", USBGPU)
  params.put_bool("UsbGpuActive", False)
  if _present and (not _compiled or _startup_failed):
    queue_usbgpu_error_tmux(params, "USB present but eGPU model unavailable at startup")

  config_realtime_process(7, 54)

  # visionipc clients
  while True:
    available_streams = VisionIpcClient.available_streams("camerad", block=False)
    if available_streams:
      use_extra_client = VisionStreamType.VISION_STREAM_WIDE_ROAD in available_streams and VisionStreamType.VISION_STREAM_ROAD in available_streams
      main_wide_camera = VisionStreamType.VISION_STREAM_ROAD not in available_streams
      break
    time.sleep(.1)

  vipc_client_main_stream = VisionStreamType.VISION_STREAM_WIDE_ROAD if main_wide_camera else VisionStreamType.VISION_STREAM_ROAD
  vipc_client_main = VisionIpcClient("camerad", vipc_client_main_stream, True)
  vipc_client_extra = VisionIpcClient("camerad", VisionStreamType.VISION_STREAM_WIDE_ROAD, False)
  cloudlog.warning(f"vision stream set up, main_wide_camera: {main_wide_camera}, use_extra_client: {use_extra_client}")

  while not vipc_client_main.connect(False):
    time.sleep(0.1)
  while use_extra_client and not vipc_client_extra.connect(False):
    time.sleep(0.1)

  cloudlog.warning(f"connected main cam with buffer size: {vipc_client_main.buffer_len} ({vipc_client_main.width} x {vipc_client_main.height})")
  if use_extra_client:
    cloudlog.warning(f"connected extra cam with buffer size: {vipc_client_extra.buffer_len} ({vipc_client_extra.width} x {vipc_client_extra.height})")

  st = time.monotonic()
  cloudlog.warning("loading model")
  model = None
  usbgpu_model_loaded = False
  if USBGPU:
    usbgpu_model = None

    def load_usbgpu_model():
      nonlocal usbgpu_model
      # Repeatedly reloading the same large PKL cannot repair a persistently down
      # PCIe link. One retry allows delayed readiness, then start the internal model.
      for attempt in range(1, USBGPU_PRECOMPILED_INIT_ATTEMPTS + 1):
        try:
          from openpilot.selfdrive.modeld.precompiled_runner import PrecompiledModelState
          usbgpu_model = PrecompiledModelState(vipc_client_main.width, vipc_client_main.height, usbgpu_pkl_path)
          return
        except Exception as exc:
          if usbgpu_pcie_not_ready(exc) and attempt < USBGPU_PRECOMPILED_INIT_ATTEMPTS:
            cloudlog.warning(f"eGPU PCIe link not ready; retrying ({attempt}/{USBGPU_PRECOMPILED_INIT_ATTEMPTS}): {exc!r}")
            time.sleep(USBGPU_INIT_RETRY_INTERVAL)
            refresh_usbgpu_device_cache()
            continue
          cloudlog.exception("eGPU model load failed")
          queue_usbgpu_error_tmux(params, "model load failed")
          return

    loader = threading.Thread(target=load_usbgpu_model, name="usbgpu-model-loader", daemon=True)
    loader.start()
    loader.join(USBGPU_MODEL_LOAD_TIMEOUT)
    if loader.is_alive():
      cloudlog.error(f"eGPU model load timed out after {USBGPU_MODEL_LOAD_TIMEOUT}s")
      queue_usbgpu_error_tmux(params, "model load timed out")
      params.put_bool("UsbGpuStartupFailed", True)
      params.put_bool("UsbGpuLoading", False)
      # A Python thread cannot be stopped safely. Terminate modeld so the
      # process restart releases every tinygrad/libusb resource, then use the
      # internal model for the rest of this ignition cycle.
      raise RuntimeError("eGPU model loader did not terminate")
    model = usbgpu_model
    if model is None:
      params.put_bool("UsbGpuStartupFailed", True)
    usbgpu_model_loaded = model is not None
    params.put_bool("UsbGpuActive", usbgpu_model_loaded)

  # Keep the internal-GPU model ready so a USB disconnect or runtime error does
  # not take modeld down while driving. It is the model selected in carrot web
  # when its compiled artifact is usable (internal_model.py), else the stock one.
  if not internal_model.requested_model().stock:
    install_clean_stop_handler()
  small_model, internal_selected = create_internal_model(vipc_client_main.width, vipc_client_main.height)
  internal_health = internal_model.HealthTracker(internal_selected)
  if usbgpu_model_loaded:
    from openpilot.selfdrive.modeld.internal_model_warmup import warm_internal_model_from_camera
    from openpilot.selfdrive.modeld.internal_model_warmup import WarmupCameraUnavailable
    try:
      if internal_selected is not None:
        internal_model.mark_loading(internal_selected)  # a native crash in the warmup counts against it
      warm_internal_model_from_camera(small_model, vipc_client_main)
      if internal_selected is not None:
        internal_model.mark_loaded(internal_selected)
    except WarmupCameraUnavailable:
      # the model never ran: keep it, and keep the eGPU; it warms up on first fallback use as the stock model does
      if internal_selected is not None:
        internal_model.mark_loaded(internal_selected)
      cloudlog.exception("internal standby model warmup had no camera frame; it will warm up on first fallback use")
    except Exception:
      if internal_selected is not None:
        # a selected model must not stay the fallback untested: the restart then uses the stock model
        internal_model.record_runtime_failure(internal_selected)
        raise
      cloudlog.exception("internal standby model warmup failed; it will warm up on first fallback use")
  if model is None:
    model = small_model
  # Keep the existing eGPU selection unchanged. Jetlink only wraps the internal model.
  if not USBGPU and os.path.isfile('/AGNOS'):
    try:
      from openpilot.selfdrive.modeld.jetlink.model import JoiningModel
      model = JoiningModel(model, vipc_client_main.width, vipc_client_main.height)
    except Exception:
      cloudlog.exception('Jetlink adapter unavailable; retaining internal model')
  # Loading is not complete until the first model result is published. The
  # first eGPU execution can spend several seconds initializing queues/kernels
  # after the PKL has loaded; clearing this here causes a false commIssue.
  usbgpu_startup_pending = usbgpu_model_loaded
  egpu_recovery = None
  internal_needs_reset = False
  if usbgpu_model_loaded:
    from openpilot.selfdrive.modeld.egpu_recovery import EgpuRecovery
    try:
      egpu_recovery = EgpuRecovery(usbgpu_pkl_path, vipc_client_main.width, vipc_client_main.height)
    except Exception:
      cloudlog.exception('eGPU background recovery unavailable')
  if not usbgpu_startup_pending:
    params.put_bool("UsbGpuLoading", False)
  cloudlog.warning(f"models loaded in {time.monotonic() - st:.1f}s, modeld starting")

  # messaging
  pm = PubMaster(["modelV2", "drivingModelData", "cameraOdometry"])
  sm = SubMaster(["deviceState", "carState", "selfdriveState", "roadCameraState", "liveCalibration", "driverMonitoringState", "carControl", "liveDelay", "carrotMan", "radarState"])

  publish_state = PublishState()
  params = Params()

  # setup filter to track dropped frames
  frame_dropped_filter = FirstOrderFilter(0., 10., 1. / ModelConstants.MODEL_RUN_FREQ)
  frame_id = 0
  last_vipc_frame_id = 0
  run_count = 0

  model_transform_main = np.zeros((3, 3), dtype=np.float32)
  model_transform_extra = np.zeros((3, 3), dtype=np.float32)
  live_calib_seen = False
  buf_main, buf_extra = None, None
  meta_main = FrameMeta()
  meta_extra = FrameMeta()


  if demo:
    CP = get_demo_car_params()
  else:
    CP = messaging.log_from_bytes(params.get("CarParams", block=True), car.CarParams)
  cloudlog.info("modeld got CarParams: %s", CP.brand)

  # TODO this needs more thought, use .2s extra for now to estimate other delays
  # TODO Move smooth seconds to action function
  lat_delay = CP.steerActuatorDelay + .2 + LAT_SMOOTH_SECONDS
  long_delay = CP.longitudinalActuatorDelay + LONG_SMOOTH_SECONDS
  prev_action = log.ModelDataV2.Action()

  DH = DesireHelper()

  frame = 0
  custom_lat_delay = 0.0
  lat_smooth_seconds = LAT_SMOOTH_SECONDS
  vEgoStopping = params.get_float("VEgoStopping") * 0.01
  camera_yaw_trim_deg = params.get_float("CameraYawTrimDeg") * 0.01
  lat_delay_dynamic = lat_smooth_seconds
  while True:
    frame += 1
    if frame % 100 == 0:
      custom_lat_delay = params.get_float("SteerActuatorDelay") * 0.01
      lat_smooth_seconds = params.get_float("LatSmoothSec") * 0.01
      long_delay = params.get_float("LongActuatorDelay")*0.01
      vEgoStopping = params.get_float("VEgoStopping") * 0.01
      camera_yaw_trim_deg = params.get_float("CameraYawTrimDeg") * 0.01
      # eGPU power follows ignition on the vehicle. Keep UI state current when
      # the USB hub is connected or removed after modeld starts.
      usbgpu_present_now = usbgpu_present()
      params.put_bool_nonblocking("UsbGpuPresent", usbgpu_present_now)
      if usbgpu_present_now:
        params.put_bool_nonblocking("UsbGpuHardwareSeen", True)

    # Keep receiving frames until we are at least 1 frame ahead of previous extra frame
    while meta_main.timestamp_sof < meta_extra.timestamp_sof + 25000000:
      buf_main = vipc_client_main.recv()
      meta_main = FrameMeta(vipc_client_main)
      if buf_main is None:
        break

    if buf_main is None:
      cloudlog.debug("vipc_client_main no frame")
      continue

    if use_extra_client:
      # Keep receiving extra frames until frame id matches main camera
      while True:
        buf_extra = vipc_client_extra.recv()
        meta_extra = FrameMeta(vipc_client_extra)
        if buf_extra is None or meta_main.timestamp_sof < meta_extra.timestamp_sof + 25000000:
          break

      if buf_extra is None:
        cloudlog.debug("vipc_client_extra no frame")
        continue

      if abs(meta_main.timestamp_sof - meta_extra.timestamp_sof) > 10000000:
        cloudlog.error(f"frames out of sync! main: {meta_main.frame_id} ({meta_main.timestamp_sof / 1e9:.5f}),\
                         extra: {meta_extra.frame_id} ({meta_extra.timestamp_sof / 1e9:.5f})")

    else:
      # Use single camera
      buf_extra = buf_main
      meta_extra = meta_main

    sm.update(0)
    desire = DH.desire
    is_rhd = sm["driverMonitoringState"].isRHD
    frame_id = sm["roadCameraState"].frameId
    v_ego = max(sm["carState"].vEgo, 0.)
    #lat_delay = sm["liveDelay"].lateralDelay + LAT_SMOOTH_SECONDS
    if sm.updated["liveCalibration"] and sm.seen['roadCameraState'] and sm.seen['deviceState']:
      device_from_calib_euler = np.array(sm["liveCalibration"].rpyCalib, dtype=np.float32)

      calib_done = sm["liveCalibration"].calStatus == log.LiveCalibrationData.Status.calibrated
      applied_yaw_trim_deg = camera_yaw_trim_deg if calib_done else 0.0

      if applied_yaw_trim_deg != 0.0:
        device_from_calib_euler[2] -= np.radians(applied_yaw_trim_deg)

      dc = DEVICE_CAMERAS[(str(sm['deviceState'].deviceType), str(sm['roadCameraState'].sensor))]
      model_transform_main = get_warp_matrix(device_from_calib_euler, dc.ecam.intrinsics if main_wide_camera else dc.fcam.intrinsics, False).astype(np.float32)
      model_transform_extra = get_warp_matrix(device_from_calib_euler, dc.ecam.intrinsics, True).astype(np.float32)
      live_calib_seen = True

    traffic_convention = np.zeros(2)
    traffic_convention[int(is_rhd)] = 1

    vec_desire = np.zeros(ModelConstants.DESIRE_LEN, dtype=np.float32)
    if desire >= 0 and desire < ModelConstants.DESIRE_LEN:
      vec_desire[desire] = 1

    # tracked dropped frames
    vipc_dropped_frames = max(0, meta_main.frame_id - last_vipc_frame_id - 1)
    frames_dropped = frame_dropped_filter.update(min(vipc_dropped_frames, 10))
    if run_count < 10: # let frame drops warm up
      frame_dropped_filter.x = 0.
      frames_dropped = 0.
    run_count = run_count + 1

    frame_drop_ratio = frames_dropped / (1 + frames_dropped)
    prepare_only = vipc_dropped_frames > 0
    if prepare_only:
      cloudlog.error(f"skipping model eval. Dropped {vipc_dropped_frames} frames")

    bufs = {name: buf_extra if 'big' in name else buf_main for name in model.vision_input_names}
    transforms = {name: model_transform_extra if 'big' in name else model_transform_main for name in model.vision_input_names}
    frame_delay = DT_MDL # compensate for time passed since the frame was captured: current_time - timestamp_eof is 50ms on average
    action_delay = DT_MDL / 2 # middle of the interval between model output (current state) and next frame (expected state)
    lat_action_t = lat_delay_dynamic + frame_delay + action_delay
    long_action_t = long_delay + frame_delay + action_delay
    inputs: dict[str, np.ndarray] = {
      'desire_pulse': vec_desire,
      'traffic_convention': traffic_convention,
      'action_t': np.array([lat_action_t, long_action_t], dtype=np.float32),
    }

    camera_ready = time.monotonic()
    mt1 = time.perf_counter()
    if hasattr(model, 'update'):
      model.update(sm, meta_main)
    # also before a warp-only frame: a native crash in the selected model's first warp counts as an unhealthy start
    internal_health.attempt(internal_model_running(model, small_model))
    try:
      model_output = model.run(bufs, transforms, inputs, prepare_only)
    except Exception as exc:
      if not params.get_bool("UsbGpuActive") or small_model is None:
        # read after the run: a Jetlink wrapper hands back to the internal model inside run() when the Jetson fails
        if internal_selected is not None and internal_model_running(model, small_model):
          internal_model.record_runtime_failure(internal_selected)  # the restart then uses the stock model
        raise
      cloudlog.exception("eGPU model failed, falling back to internal GPU")
      queue_usbgpu_error_tmux(params, "runtime model execution failed")
      params.put_bool("UsbGpuActive", False)
      params.put_bool("UsbGpuStartupFailed", True)
      params.put_bool("UsbGpuLoading", False)
      usbgpu_startup_pending = False
      model = small_model
      if internal_needs_reset:
        model.reset()
        internal_needs_reset = False
      if egpu_recovery is not None:
        try:
          egpu_recovery.failed(exc)
        except Exception:
          cloudlog.exception('eGPU recovery could not be armed')
          egpu_recovery = None
      else:
        log_event('retry_stopped', reason='background recovery unavailable', retry=False, active_model='internal')
      run_count = 0
      # The failed USB wait can outlive this camera buffer by a second. Receive
      # a fresh synchronized pair before running/publishing the internal model.
      last_vipc_frame_id = meta_main.frame_id
      continue
    mt2 = time.perf_counter()
    model_execution_time = mt2 - mt1

    if model_output is not None:
      modelv2_send = messaging.new_message('modelV2')
      drivingdata_send = messaging.new_message('drivingModelData')
      posenet_send = messaging.new_message('cameraOdometry')

      lat_smooth_seconds_dynamic, y_std_1s, lat_smooth_extra = get_lat_smooth_seconds_dynamic(
          model_output,
          lat_smooth_seconds,
        )
      if custom_lat_delay > 0.0:
        lat_delay_dynamic = custom_lat_delay + lat_smooth_seconds_dynamic
      else:
        lat_delay_dynamic = sm["liveDelay"].lateralDelay + lat_smooth_seconds_dynamic

      action = get_action_from_model(model_output, prev_action, lat_action_t, long_action_t, v_ego, lat_smooth_seconds_dynamic, vEgoStopping)
      prev_action = action
      model_output_valid = live_calib_seen and getattr(model, 'output_valid', True)
      fill_model_msg(modelv2_send, model_output, action,
                     publish_state, meta_main.frame_id, meta_extra.frame_id, frame_id,
                     frame_drop_ratio, meta_main.timestamp_eof, model_execution_time,
                     model_output_valid)

      desire_state = modelv2_send.modelV2.meta.desireState
      l_lane_change_prob = desire_state[log.Desire.laneChangeLeft]
      r_lane_change_prob = desire_state[log.Desire.laneChangeRight]
      lane_change_prob = l_lane_change_prob + r_lane_change_prob
      DH.update(sm['carState'], modelv2_send.modelV2, sm['carControl'].latActive, lane_change_prob, sm['carrotMan'], sm['radarState'])
      modelv2_send.modelV2.meta.laneChangeState = DH.lane_change_state
      modelv2_send.modelV2.meta.laneChangeDirection = DH.lane_change_direction
      modelv2_send.modelV2.meta.desireLog = DH.desireLog #carrot
      drivingdata_send.drivingModelData.meta.laneChangeState = DH.lane_change_state
      drivingdata_send.drivingModelData.meta.laneChangeDirection = DH.lane_change_direction

      modelv2_send.modelV2.meta.laneWidthLeft = float(DH.left.lane_width)
      modelv2_send.modelV2.meta.laneWidthRight = float(DH.right.lane_width)
      modelv2_send.modelV2.meta.distanceToRoadEdgeLeft = float(DH.left.dist_to_edge)
      modelv2_send.modelV2.meta.distanceToRoadEdgeRight = float(DH.right.dist_to_edge)
      modelv2_send.modelV2.meta.desire = DH.desire
      modelv2_send.modelV2.meta.laneChangeProb = DH.lane_change_ll_prob
      modelv2_send.modelV2.meta.modelTurnSpeed = float(DH.model_turn_speed)
      modelv2_send.modelV2.meta.laneChangeAvailableLeft = DH.lane_change_available_left
      modelv2_send.modelV2.meta.laneChangeAvailableRight = DH.lane_change_available_right
      mt3 = time.perf_counter()
      drivingdata_send.drivingModelData.modelExecutionTime = mt3 - mt1

      fill_driving_model_data(drivingdata_send, modelv2_send)
      fill_pose_msg(posenet_send, model_output, meta_main.frame_id, vipc_dropped_frames, meta_main.timestamp_eof,
                    model_output_valid)
      pm.send('modelV2', modelv2_send)
      pm.send('drivingModelData', drivingdata_send)
      pm.send('cameraOdometry', posenet_send)
      internal_health.publish(internal_model_running(model, small_model))
      if usbgpu_startup_pending:
        # Clear only after all first-frame outputs are on the bus so selfdrived
        # cannot observe "ready" before modelV2 and its dependants can run.
        params.put_bool("UsbGpuLoading", False)
        usbgpu_startup_pending = False
        cloudlog.warning("eGPU first model output published; startup complete")
        log_event('live_output_resumed', frame_id=meta_main.frame_id, active_model='eGPU')
    last_vipc_frame_id = meta_main.frame_id
    if egpu_recovery is not None and model is small_model:
      try:
        # Observe actual publication and full post-camera work, not just a
        # successful GPU call. Recovery never supplies a substitute prediction.
        now = time.monotonic()
        healthy_output = (model_output is not None and modelv2_send.valid and
                          0 <= now - meta_main.timestamp_eof * 1e-9 < .15)
        egpu_recovery.observe(healthy_output, now - camera_ready, vipc_dropped_frames)
        recovered = egpu_recovery.tick(sm, params.get_bool('UsbGpuPresent'))
        if recovered is not None:
          model = recovered
          internal_needs_reset = True
          params.put_bool('UsbGpuStartupFailed', False)
          params.put_bool('UsbGpuActive', True)
          params.put_bool('UsbGpuLoading', True)
          usbgpu_startup_pending = True
          run_count = 0
          cloudlog.warning('eGPU recovered; selected at the vehicle-state transition gate')
      except Exception:
        cloudlog.exception('eGPU recovery disabled; retaining internal model')
        if egpu_recovery.task is not None:
          egpu_recovery.task.cancel.set()
        egpu_recovery = None


if __name__ == "__main__":
  try:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--demo', action='store_true', help='A boolean for demo mode.')
    args = parser.parse_args()
    main(demo=args.demo)
  except KeyboardInterrupt:
    cloudlog.warning("got SIGINT")
