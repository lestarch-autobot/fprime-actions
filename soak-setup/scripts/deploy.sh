#!/usr/bin/env bash
#
# Platform-dispatched deploy step.
#   linux         : start FSW locally
#   linux-remote  : scp binary + service files to the FSW Pi over SSH, start it.
#                   Remote user is 'fprime' with passwordless sudo restricted to
#                   systemctl, journalctl, setcap, and tee pinned to
#                   /etc/systemd/system/fprime-soak-*.service (no other sudo use).
#   pico2         : fprime-ci already flashed the board; verify the serial device is still active.

set -euo pipefail

if [[ "${PLATFORM}" == "pico2" ]]; then
  FSW_DEVICE="${FSW_DEVICE:-/dev/pico2}"

  if [ -e "${FSW_DEVICE}" ]; then
    echo "[INFO] Serial device ${FSW_DEVICE} detected"
    exit 0
  fi

  echo "::warning::Serial device ${FSW_DEVICE} not found"
  exit 1
fi

# linux vs linux-remote: same systemd flow; ${REMOTE} is the SSH prefix when remote.
# shellcheck source=services.sh
. "${ACTION_PATH}/scripts/services.sh"

FSW_USER="fprime"
LOCAL_INSTALL_DIR="${HOME}/fprime-soak-${DEPLOYMENT_NAME}"
TEMPLATES="${ACTION_PATH}/templates"
SERVICE_NAME="fprime-soak-fsw-${DEPLOYMENT_NAME}"

if [[ "${PLATFORM}" == "linux-remote" ]]; then
  FSW_HOST="${FSW_USER}@${FSW_IP}"
  REMOTE="ssh ${FSW_HOST}"
  INSTALL_DIR="/home/${FSW_USER}/fprime-soak-${DEPLOYMENT_NAME}"
  SERVICE_USER="${FSW_USER}"
  # FSW launch args are deployment-specific: a TCP FSW wants "-a <addr> -p <port>",
  # a radio-only FSW takes none. Caller supplies them via fsw-args (default empty).
  FSW_ARGS="${FSW_ARGS:-}"
  need_linger "${REMOTE}"
  stop_service "${REMOTE}" "${SERVICE_NAME}"
  on "${REMOTE}" "rm -rf ${INSTALL_DIR:?} && mkdir -p ${INSTALL_DIR:?}/bin"
  scp "${LOCAL_INSTALL_DIR}/bin/fsw" "${FSW_HOST}:${INSTALL_DIR}/bin/fsw" >/dev/null
  on "${REMOTE}" "chmod +x ${INSTALL_DIR}/bin/fsw"
  # Files the flight software reads from its working directory (parameters, tables, sequences)
  # tar, not scp -r: the older scp protocol refuses a source of "."
  if [ -d artifacts/flight ]; then tar -C artifacts/flight -cf - . | on "${REMOTE}" "tar -C ${INSTALL_DIR} -xf -"; fi
else
  REMOTE=""
  INSTALL_DIR="${LOCAL_INSTALL_DIR}"
  SERVICE_USER="$(whoami)"
  FSW_ARGS="${FSW_ARGS:--a 127.0.0.1 -p 50000}"
  need_linger ""
  stop_service "" "${SERVICE_NAME}"
  if [ -d artifacts/flight ]; then cp -r artifacts/flight/. "${INSTALL_DIR}/"; fi
fi

# Grant CAP_SYS_NICE so the FSW can set real-time thread priorities. Needs root: not in user scope,
# where the FSW runs with the priorities its user may set.
if [ "${SERVICE_SCOPE}" = system ]; then
  on "${REMOTE}" "sudo setcap cap_sys_nice=eip ${INSTALL_DIR}/bin/fsw"
fi

render_unit "${TEMPLATES}/fsw.service.template" "${SERVICE_USER}" \
  | sed -e "s#__INSTALL_DIR__#${INSTALL_DIR}#g" -e "s#__FSW_ARGS__#$(escape_sed "${FSW_ARGS}")#g" \
  | install_unit "${REMOTE}" "${SERVICE_NAME}"

start_service "${REMOTE}" "${SERVICE_NAME}"
