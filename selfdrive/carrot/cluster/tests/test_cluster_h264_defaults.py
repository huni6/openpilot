"""Encoder defaults for the external HUD's H.264 stream to the TURZX 9.2 panel."""
import sys
from pathlib import Path

BUNDLE = Path(__file__).resolve().parents[1]
if str(BUNDLE) not in sys.path:
  sys.path.insert(0, str(BUNDLE))

from cluster_h264_pipeline import DEFAULT_H264_SLICE_MAX_BYTES


def test_native_h264_sends_one_slice_per_frame_by_default():
  # The TURZX panel falls behind on the encoder's byte-capped slices for the ambient screen and the custom cluster
  # (its decode queue grew ~2 frames per 3 sent); with one slice per frame it keeps up in every layout.
  assert DEFAULT_H264_SLICE_MAX_BYTES == 0
