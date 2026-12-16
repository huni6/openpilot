"""Selectable internal (comma GPU) driving model.

The stock model stays the built-in artifact (models/driving_tinygrad.pkl). The user can pick another driving
model from the pinned catalog below in the carrot web. internal_model_manager downloads its ONNX (pinned size and
sha256), checks that its inputs and outputs match a layout modeld can run, and compiles it on the device while
parked. modeld uses it at the next start only when the compiled artifact matches the current modeld/tinygrad build
and camera, and falls back to the stock model on any mismatch, load failure or repeated crash. When an eGPU model
drives, the selected model is the standby the eGPU falls back to.

Ported from WIP-FR (leehyuk1108/carrotpilot 09d3d0a3..fedd650e) without its live switch and weight-patch models.

Kept light on purpose: modeld imports this at startup.
"""
from __future__ import annotations

import json
import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

STOCK_ID = "CD210"
# Starts that did not reach HEALTHY_PUBLISHES before modeld stopped. Two in a row block the model until the user
# selects it again, so a model that crashes modeld cannot keep taking it down.
MAX_UNHEALTHY_STARTS = 2
BLOCK_REASONS = ("load_failed", "runtime_failed", "crashed")  # kept as the reason while the model stays blocked
HEALTHY_PUBLISHES = 100  # 5 s of published modelV2 at 20 Hz
MODELS_DIR = Path(__file__).resolve().parent / "models"
ONNX_NAME = "driving_supercombo.onnx"
PKL_NAME = "driving_tinygrad.pkl"
COMPILED_NAME = "compiled.json"


@dataclass(frozen=True)
class InternalModel:
  id: str
  name: str
  size: int  # the ONNX that is compiled
  sha256: str
  url: str | None  # None: the built-in stock artifact; else the ONNX
  checkpoint: str
  recommended: bool = False
  experimental: bool = False

  @property
  def stock(self) -> bool:
    return self.url is None


STOCK_SHA256 = "f73a9e535523d5e9acb9e642c64e33d631825dc8ba74123757d107cedd047bb5"
STOCK_SIZE = 60_792_584

# Only models one of the two contracts in contract_errors accepts: the stock queue layout (with a 24- or 32-frame
# history) or the state-queue layout of upstream #38916. Anything else needs modeld changes first.
# comma moved its LFS objects to this Hugging Face bucket, addressed by sha256
HF_LFS = "https://huggingface.co/buckets/commaai/openpilot-lfs/resolve/sha256"

CATALOG: tuple[InternalModel, ...] = (
  # Upstream CD210 (#37050) re-exported the weights of the WMI model (#36798, sunnypilot "WMI V12") unchanged.
  InternalModel(
    id="CD210", name="CD210 = WMI V12", size=STOCK_SIZE, sha256=STOCK_SHA256, url=None,
    checkpoint="6a7d09ad-bcc9-43bc-916d-29287e60cee2/200+a27b3122-733e-4a65-938b-acfebebbe5e8/100",
  ),
  # "Cheddar" (commaai/openpilot #39255, merged b3ab22ef, 2026-11-17): comma's small on-device model before Scarab,
  # history queues inside the ONNX (#38916, 32 frames) with an action head. comma published it as
  # 26ada517-d522-4c97-b358-c91c34bf40b1/16384; the LFS object comes from comma's Hugging Face bucket, addressed by
  # sha256. Carrot (ajouatom carrot-wip) ran it as its internal model on 11/19-11/20 and went back to CD210.
  InternalModel(
    id="CHEDDAR", name="Cheddar", size=69_671_018,
    sha256="350a47ea36e554fb71634c7361b2c2a2a3da07ecb211a4c6cff3d2c3013d1d82",
    url=f"{HF_LFS}/350a47ea36e554fb71634c7361b2c2a2a3da07ecb211a4c6cff3d2c3013d1d82",
    checkpoint="c8198a2a-674c-4c0b-af1d-e7c4bb28cbf8/40960/26ada517-d522-4c97-b358-c91c34bf40b1/16384",
    experimental=True,
  ),
  # "Scarab", the small on-device model of openpilot 1.0 (commaai/openpilot 5df3948e, 2026-12-15; PR #39636 renamed it
  # from "Crumbly Cheddar"). FastViT-T12 encoder (7.1M) distilled from the big "Springbok", pre-trained on 2M driving
  # segments and post-trained with reinforcement learning in comma's world model. Same state-queue layout as Cheddar.
  InternalModel(
    id="SCARAB", name="Scarab (openpilot 1.0)", size=69_699_274,
    sha256="586696c9557db8523c1bf47d21e6dcb6bfd7a6076eab39e550dbaa21cf80840c",
    url=f"{HF_LFS}/586696c9557db8523c1bf47d21e6dcb6bfd7a6076eab39e550dbaa21cf80840c",
    checkpoint="22843c35-4236-4971-bc3b-934fb0cddfc2/40960/b387361f-2abe-4fd3-b341-2f920dcd4aea/1",
    experimental=True,
  ),
)

# The stock model's contract (driving_supercombo.onnx, CD210). modeld, the compiler and the parser assume it. The
# history may also be 32 frames (features_buffer (1, 32, 512), desire_pulse (1, 33, 8)): compile_modeld sizes its
# queues from the model's input shapes.
REQUIRED_INPUTS: dict[str, tuple[int, ...]] = {
  "img": (1, 12, 128, 256),
  "big_img": (1, 12, 128, 256),
  "desire_pulse": (1, 25, 8),
  "traffic_convention": (1, 2),
  "action_t": (1, 2),
  "features_buffer": (1, 24, 512),
}
REQUIRED_HEADS: dict[str, int] = {
  "meta": 55, "desire_pred": 32, "pose": 12, "wide_from_device_euler": 6, "road_transform": 12,
  "lane_lines": 528, "lane_lines_prob": 8, "road_edges": 264, "lead": 144, "lead_prob": 3,
  "hidden_state": 512, "plan": 990, "desire_state": 8,
}
# 'action': [lateral accel, accel, ...], used by modeld.get_action_from_model when present
OPTIONAL_HEADS: dict[str, int] = {"action": 4}
# features_buffer lengths (past 5 Hz frames) the queue layout may have; desire_pulse is one longer
QUEUE_HISTORIES = (24, 32)
FRAME_SKIP = 4  # MODEL_RUN_FREQ // MODEL_CONTEXT_FREQ, the 20 Hz steps per history frame
# The state-queue contract (upstream #38916, compile_modeld_state.py): the newest warped frame of both cameras and
# the raw desire pulse in, the queues compile_modeld keeps on the host for the stock layout as state_* inputs that
# come back as next_state_* outputs of the same shape.
STATE_INPUTS: dict[str, tuple[int, ...]] = {
  "new_img": (2, 6, 128, 256),
  "desire": (8,),
  "traffic_convention": (1, 2),
  "action_t": (1, 2),
  "state_img_q": (2, FRAME_SKIP + 1, 6, 128, 256),  # two frames FRAME_SKIP apart per camera
}


def queue_history_inputs(history: int) -> dict[str, tuple[int, ...]]:
  return {**REQUIRED_INPUTS, "desire_pulse": (1, history + 1, 8), "features_buffer": (1, history, 512)}


def state_history_inputs(history: int) -> dict[str, tuple[int, ...]]:
  return {**STATE_INPUTS, "state_desire_q": (FRAME_SKIP * (history + 1), 1, 8), "state_feat_q": (FRAME_SKIP * history, 1, 512)}


def contract_kind(metadata: dict[str, Any]) -> str:
  """'state' for the state-queue layout (it has a new_img input), else 'queue'."""
  return "state" if "new_img" in (metadata.get("input_shapes") or {}) else "queue"


def find(model_id: Any) -> InternalModel | None:
  return next((m for m in CATALOG if m.id == model_id), None)


def stock_model() -> InternalModel:
  model = find(STOCK_ID)
  assert model is not None and model.stock
  return model


def base_dir() -> Path:
  if override := os.getenv("CARROT_INTERNAL_MODEL_DIR"):
    return Path(override)
  if Path("/TICI").is_file():
    return Path("/data/media/0/carrot/models/internal")
  return Path.home() / ".comma" / "models" / "internal"


def model_dir(model: InternalModel) -> Path:
  return base_dir() / f"{model.id}-{model.sha256[:16]}"


def stock_onnx_path() -> Path:
  return MODELS_DIR / ONNX_NAME


def onnx_path(model: InternalModel) -> Path:
  return model_dir(model) / ONNX_NAME


def pkl_path(model: InternalModel) -> Path:
  return model_dir(model) / PKL_NAME


def compiled_path(model: InternalModel) -> Path:
  return model_dir(model) / COMPILED_NAME


def request_path() -> Path:
  return base_dir() / "request.json"


def status_path() -> Path:
  return base_dir() / "status.json"


def runtime_path() -> Path:
  return base_dir() / "runtime.json"


def read_json(path: Path) -> dict[str, Any]:
  try:
    with path.open(encoding="utf-8") as f:
      value = json.load(f)
    return value if isinstance(value, dict) else {}
  except (OSError, ValueError):
    return {}


def write_json(path: Path, value: dict[str, Any]) -> None:
  path.parent.mkdir(parents=True, exist_ok=True)
  fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
  try:
    with os.fdopen(fd, "w", encoding="utf-8") as f:
      json.dump(value, f, sort_keys=True)
      f.flush()
      os.fsync(f.fileno())
    os.replace(tmp, path)
  except BaseException:
    try:
      os.unlink(tmp)
    except OSError:
      pass
    raise


def requested_model() -> InternalModel:
  """The model the user selected; stock for a missing, unknown or malformed request."""
  return find(read_json(request_path()).get("id")) or stock_model()


def request_token() -> int:
  """Changes with every selection in the carrot web (also of the same model)."""
  try:
    return int(read_json(request_path()).get("token") or 0)
  except (TypeError, ValueError):
    return 0


def write_request(model: InternalModel, now: float | None = None) -> dict[str, Any]:
  request = {"id": model.id, "token": int((now if now is not None else time.time()) * 1000)}
  write_json(request_path(), request)
  return request


def current_build_stamp() -> str:
  """The stamp launch_chffrplus.sh writes after building modeld (modeld dir + tinygrad tree hashes)."""
  try:
    return (MODELS_DIR / ".build_stamp").read_text().strip()
  except OSError:
    return ""


def _input_errors(inputs: dict[str, tuple[int, ...]], required: dict[str, tuple[int, ...]]) -> list[str]:
  errors: list[str] = []
  for name, shape in required.items():
    if name not in inputs:
      errors.append(f"missing input {name}")
    elif inputs[name] != shape:
      errors.append(f"input {name} shape {inputs[name]} != {shape}")
  for name in sorted(set(inputs) - set(required)):
    errors.append(f"unexpected input {name}")
  return errors


def _history(inputs: dict[str, tuple[int, ...]], kind: str) -> int:
  """The history length the model's own inputs name, if it is one of QUEUE_HISTORIES (else the stock one)."""
  if kind == "state":
    shape = inputs.get("state_feat_q") or ()
    candidate = shape[0] // FRAME_SKIP if len(shape) == 3 and shape[0] % FRAME_SKIP == 0 else None
  else:
    shape = inputs.get("features_buffer") or ()
    candidate = shape[1] if len(shape) == 3 else None
  return candidate if candidate in QUEUE_HISTORIES else QUEUE_HISTORIES[0]


def contract_errors(metadata: dict[str, Any]) -> list[str]:
  """Differences from the contracts modeld can run (the stock queue layout with a 24- or 32-frame history, or the
  state-queue layout); empty when the model can replace the stock one."""
  inputs = {str(k): tuple(int(x) for x in v) for k, v in (metadata.get("input_shapes") or {}).items()}
  outputs = {str(k): tuple(int(x) for x in v) for k, v in (metadata.get("output_shapes") or {}).items()}
  kind = contract_kind(metadata)
  history = _history(inputs, kind)
  if kind == "state":
    required = state_history_inputs(history)
    errors = _input_errors(inputs, required)
    states = [name for name in required if name.startswith("state_")]
    for name in states:
      want = f"next_{name}"
      if want not in outputs:
        errors.append(f"missing output {want}")
      elif outputs[want] != required[name]:
        errors.append(f"output {want} shape {outputs[want]} != {required[name]}")
    errors += [f"unexpected output {name}" for name in sorted(set(outputs) - {"outputs", *(f"next_{n}" for n in states)})]
    if "outputs" not in outputs:
      errors.append("missing output outputs")
      return errors
    out_shape = outputs["outputs"]
  else:
    errors = _input_errors(inputs, queue_history_inputs(history))
    if len(outputs) != 1:
      errors.append(f"expected one output, got {len(outputs)}")
      return errors
    out_shape = next(iter(outputs.values()))
  if len(out_shape) != 2 or out_shape[0] != 1 or out_shape[1] <= 0:
    errors.append(f"output shape {out_shape} is not (1, N)")
    return errors
  width = out_shape[1]

  slices = metadata.get("output_slices") or {}
  for name, size in {**REQUIRED_HEADS, **OPTIONAL_HEADS}.items():
    if name not in slices:
      if name in REQUIRED_HEADS:
        errors.append(f"missing head {name}")
      continue
    s = slices[name]
    start, stop = getattr(s, "start", None), getattr(s, "stop", None)
    if not isinstance(start, int) or not isinstance(stop, int) or not 0 <= start < stop <= width:
      errors.append(f"head {name} slice {start}:{stop} outside the output")
    elif stop - start != size:
      errors.append(f"head {name} width {stop - start} != {size}")
  for name in sorted(set(slices) - set(REQUIRED_HEADS) - set(OPTIONAL_HEADS) - {"pad"}):
    errors.append(f"unexpected head {name}")
  return errors


def artifact_problem(model: InternalModel, cam_w: int, cam_h: int, stamp: str | None = None) -> str | None:
  """Why the compiled artifact of a downloaded model cannot be used now; None when it can."""
  compiled = read_json(compiled_path(model))
  if not compiled:
    return "not_compiled"
  if compiled.get("sha256") != model.sha256:
    return "not_compiled"
  stamp = current_build_stamp() if stamp is None else stamp
  if not stamp or compiled.get("stamp") != stamp:
    return "stale_build"
  if [cam_w, cam_h] not in compiled.get("cameras", []):
    return "camera"
  path = pkl_path(model)
  try:
    if path.stat().st_size != compiled.get("pkl_size"):
      return "missing"
  except OSError:
    return "missing"
  return None


@dataclass(frozen=True)
class Selected:
  model: InternalModel
  pkl_path: Path


_KEEP = object()


def artifact_id(model: InternalModel) -> Any:
  """Which compilation of the model's artifact this is: crash counts belong to one compiled artifact."""
  return read_json(compiled_path(model)).get("compiled_at")


def _write_runtime(active: InternalModel, sha256: str | None, pending: bool, unhealthy: int, reason: str | None,
                   now: float | None = None, loading: bool = False, used: bool = False, artifact: Any = _KEEP) -> None:
  # loading: modeld is loading the selected artifact (a native crash there counts as an unhealthy start)
  # pending: the selected model has started producing outputs but is not healthy yet
  # used: the selected model produced outputs in this modeld start (an eGPU/Jetlink model may run instead)
  # artifact: the compilation unhealthy_starts counts against (artifact_id); kept from the record unless given
  if artifact is _KEEP:
    previous = read_json(runtime_path())
    artifact = previous.get("artifact") if previous.get("sha256") == sha256 else None
  write_json(runtime_path(), {
    "active_id": active.id, "sha256": sha256, "pending": pending, "loading": loading, "used": used,
    "unhealthy_starts": unhealthy, "fallback_reason": reason, "updated_at": now if now is not None else time.time(),
    "artifact": artifact,
  })


def _previous_count(model: InternalModel, artifact: Any) -> tuple[int, str | None]:
  """Unhealthy starts so far of this compiled artifact (with a start that stopped while loading or before healthy
  counted), and the reason it was blocked for. A new compilation (after a build change, a load failure applied
  again, or for the first time) starts from zero."""
  previous = read_json(runtime_path())
  if previous.get("sha256") != model.sha256 or previous.get("artifact") != artifact:
    return 0, None
  unhealthy = int(previous.get("unhealthy_starts") or 0)
  if previous.get("pending") or previous.get("loading"):
    unhealthy += 1   # a start in which only an eGPU/Jetlink model ran is not counted (pending stays False)
  reason = previous.get("fallback_reason")
  return unhealthy, reason if reason in BLOCK_REASONS else None


def select_for_modeld(cam_w: int, cam_h: int, now: float | None = None) -> Selected | None:
  """The selected custom model for this modeld start, or None for the stock model. Never raises."""
  try:
    model = requested_model()
    stock = stock_model()
    if model.stock:
      _write_runtime(stock, None, False, 0, None, now)
      return None
    artifact = artifact_id(model)
    unhealthy, block_reason = _previous_count(model, artifact)
    problem = artifact_problem(model, cam_w, cam_h)
    if problem is not None:
      # the same artifact (a camera mismatch, say) keeps its count: a blocked model stays blocked until selected again
      reason = (block_reason or "crashed") if unhealthy >= MAX_UNHEALTHY_STARTS else problem
      _write_runtime(stock, model.sha256, False, unhealthy, reason, now, artifact=artifact)
      return None
    if unhealthy >= MAX_UNHEALTHY_STARTS:
      _write_runtime(stock, model.sha256, False, unhealthy, block_reason or "crashed", now, artifact=artifact)
      return None
    _write_runtime(model, model.sha256, False, unhealthy, None, now, loading=True, artifact=artifact)
    return Selected(model, pkl_path(model))
  except Exception:
    return None


def mark_loading(selected: Selected, now: float | None = None) -> None:
  """modeld is running the selected model outside the main loop (eGPU standby warmup); a crash there counts."""
  try:
    runtime = read_json(runtime_path())
    _write_runtime(selected.model, selected.model.sha256, False, int(runtime.get("unhealthy_starts") or 0), None, now,
                   loading=True)
  except Exception:
    pass


def mark_loaded(selected: Selected, now: float | None = None) -> None:
  try:
    runtime = read_json(runtime_path())
    _write_runtime(selected.model, selected.model.sha256, False, int(runtime.get("unhealthy_starts") or 0), None, now)
  except Exception:
    pass


def record_load_failure(selected: Selected, now: float | None = None) -> None:
  _block(selected, "load_failed", now)


def record_runtime_failure(selected: Selected, now: float | None = None) -> None:
  """modeld is about to stop on an inference error or non-finite output of the selected model; its restart uses stock."""
  _block(selected, "runtime_failed", now)


def _block(selected: Selected, reason: str, now: float | None) -> None:
  try:
    _write_runtime(stock_model(), selected.model.sha256, False, MAX_UNHEALTHY_STARTS, reason, now)
  except Exception:
    pass


class HealthTracker:
  """Tracks the selected internal model in this modeld start.

  From its first inference until HEALTHY_PUBLISHES of its own outputs it is pending: if modeld then stops without
  the clean-stop mark (mark_clean_stop, written when the manager stops modeld), the next start counts it as
  unhealthy. Handing over to an eGPU/Jetlink model does not end pending, so a crash when it takes back over is
  still counted; a normal stop is not. "used" follows which model produces the outputs, for the carrot web card.
  """

  def __init__(self, selected: Selected | None):
    self.selected = selected
    self.published = 0
    self.pending = False
    self.healthy = False
    self.used: bool | None = None

  def _write(self) -> None:
    assert self.selected is not None
    try:
      runtime = read_json(runtime_path())
      unhealthy = 0 if self.healthy else int(runtime.get("unhealthy_starts") or 0)
      _write_runtime(self.selected.model, self.selected.model.sha256, self.pending, unhealthy, None, used=bool(self.used))
    except Exception:
      pass

  def attempt(self, internal: bool = True) -> None:
    """Called before an inference: whether the selected internal model is about to produce the output."""
    if self.selected is None or not internal or self.pending or self.healthy:
      return
    self.pending = True   # "used" waits for a published output (publish)
    self._write()

  def publish(self, produced_by_internal: bool = True) -> None:
    if self.selected is None:
      return
    changed = self.used != produced_by_internal   # also the first output (used was unknown)
    self.used = produced_by_internal
    if produced_by_internal and not self.healthy:
      self.published += 1
      if self.published >= HEALTHY_PUBLISHES:
        self.healthy, self.pending, changed = True, False, True
    if changed:
      self._write()


def mark_clean_stop() -> None:
  """The manager is stopping modeld (SIGINT): this start ended normally, also while it was still loading.

  The runtime record was rewritten by this start's select_for_modeld, so its pending/loading flags are this start's.
  """
  try:
    runtime = read_json(runtime_path())
    if runtime.get("pending") or runtime.get("loading"):
      runtime.update({"pending": False, "loading": False, "stopped_cleanly": True})
      write_json(runtime_path(), runtime)
  except Exception:
    pass


def reset_runtime_block(model: InternalModel) -> None:
  """A new selection by the user retries a model that was blocked after crashing. After a load failure the compiled
  artifact itself may be broken (its size still matching), so it is compiled again first."""
  runtime = read_json(runtime_path())
  if runtime.get("sha256") != model.sha256:
    return
  if runtime.get("fallback_reason") == "load_failed":
    compiled_path(model).unlink(missing_ok=True)
  if runtime.get("pending") or runtime.get("unhealthy_starts") or runtime.get("fallback_reason") in BLOCK_REASONS:
    # the reason is consumed with the block, so applying the model again later does not compile it once more
    runtime.update({"pending": False, "unhealthy_starts": 0,
                    "fallback_reason": None if runtime.get("fallback_reason") in BLOCK_REASONS else runtime.get("fallback_reason")})
    write_json(runtime_path(), runtime)
