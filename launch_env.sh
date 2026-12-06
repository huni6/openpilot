#!/usr/bin/env bash

export OMP_NUM_THREADS=1
export MKL_NUM_THREADS=1
export NUMEXPR_NUM_THREADS=1
export OPENBLAS_NUM_THREADS=1
export VECLIB_MAXIMUM_THREADS=1

# models get lower priority than ui
# - ui is ~5ms
# - modeld is 20ms
# - DM is 10ms
# in order to run ui at 60fps (16.67ms), we need to allow
# it to preempt the model workloads. we have enough
# headroom for this until ui is moved to the CPU.
export QCOM_PRIORITY=12

if [ -z "$AGNOS_VERSION" ]; then
  export AGNOS_VERSION="19.8-carrot-bt1"
fi

export STAGING_ROOT="/data/safe_staging"

# AGNOS 19's system Python has no aiohttp, aiortc, av or msgpack; launch_chffrplus.sh
# installs them into pydeps and puts that on PYTHONPATH only for the manager. Tools
# started outside the manager that source this file (the CarrotLink sidecar runs
# its aiohttp server this way) need the same packages, so expose pydeps here too.
# Always move it to the front, like launch_chffrplus.sh does, so an older copy of
# the same package earlier on an inherited PYTHONPATH can't shadow it.
_launch_env_dir="$( cd "$( dirname "${BASH_SOURCE[0]:-$0}" )" >/dev/null 2>&1 && pwd )"
if [ -n "$_launch_env_dir" ] && [ -d "$_launch_env_dir/pydeps" ]; then
  _launch_env_pydeps="$_launch_env_dir/pydeps"
  _launch_env_path=":${PYTHONPATH:-}:"
  while [ "${_launch_env_path#*":$_launch_env_pydeps:"}" != "$_launch_env_path" ]; do
    _launch_env_path="${_launch_env_path/":$_launch_env_pydeps:"/:}"
  done
  _launch_env_path="${_launch_env_path#:}"
  _launch_env_path="${_launch_env_path%:}"
  export PYTHONPATH="$_launch_env_pydeps${_launch_env_path:+:$_launch_env_path}"
  unset _launch_env_pydeps _launch_env_path
fi
unset _launch_env_dir
