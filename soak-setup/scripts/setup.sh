#!/usr/bin/env bash
#
# Soak setup: stage build artifacts into $HOME/fprime-soak-<deployment>,
# build the soak virtualenv, and start the persistent GDS service.

set -euo pipefail

PLATFORM="${PLATFORM}"
INSTALL_DIR="${HOME}/fprime-soak-${DEPLOYMENT_NAME}"
TEMPLATES="${ACTION_PATH}/templates"
SERVICE_NAME="fprime-soak-gds-${DEPLOYMENT_NAME}"
ZMQ_TRANSPORT="--zmq-transport ipc:///tmp/fprime-server-${DEPLOYMENT_NAME}-in ipc:///tmp/fprime-server-${DEPLOYMENT_NAME}-out"

# shellcheck source=services.sh
. "${ACTION_PATH}/scripts/services.sh"

# Stop the ground service of the soak before, then delete its install directory
need_linger ""
if [ -z "${GROUND_COMMAND:-}" ] && [ ! -d artifacts/int ]; then
  echo "::error::No artifacts/int: the default soak test has no tests to run"
  exit 1
fi
stop_service "" "${SERVICE_NAME}"
rm -rf "${INSTALL_DIR}"

mkdir -p "${INSTALL_DIR}"/{bin,dict,gds-logs,ComLoggerFiles,test}
echo "# SOAK STARTED $(date +%Y-%m-%dT%H:%M:%S)" > "${INSTALL_DIR}/soak.log"

case "${PLATFORM}" in
  linux|linux-remote)
    echo "[INFO] Staging Linux artifacts"
    cp artifacts/build-artifacts/*/*/dict/*TopologyDictionary.json "${INSTALL_DIR}/dict/"
    cp artifacts/fprime-gds.yml "${INSTALL_DIR}/fprime-gds.yml" 2>/dev/null || true
    if [ -d artifacts/int ]; then cp -r artifacts/int/. "${INSTALL_DIR}/test/"; fi
    # Exactly one executable: a build may install data files (a parameter database) beside it
    mapfile -t BINARIES < <(find artifacts/build-artifacts/*/*/bin -maxdepth 1 -type f \( -perm -u+x -o -name '*.elf' \) 2>/dev/null)
    if [ "${#BINARIES[@]}" -eq 0 ]; then mapfile -t BINARIES < <(find artifacts/build-artifacts/*/*/bin -maxdepth 1 -type f); fi
    if [ "${#BINARIES[@]}" -ne 1 ]; then
      echo "::error::Expected one flight binary in artifacts/build-artifacts/*/*/bin, found ${#BINARIES[@]}"
      exit 1
    fi
    cp "${BINARIES[0]}" "${INSTALL_DIR}/bin/fsw"
    chmod +x "${INSTALL_DIR}/bin/fsw"
    # Files of the deployment's own ground: tests, configuration, scripts of its ground-command
    if [ -d artifacts/ground ]; then cp -r artifacts/ground/. "${INSTALL_DIR}/"; fi
    ;;
  pico2)
    # fprime-ci archives ./build-artifacts (plus dictionary/executable/test-scripts
    # by basename) into archive.tar.gz.
    echo "[INFO] Staging Pico 2 artifacts from fprime-ci build"
    echo "[INFO] Extracting archive.tar.gz"
    tar -xzf ./archive.tar.gz
    cp ./build-artifacts/*/*/dict/*TopologyDictionary.json "${INSTALL_DIR}/dict/"
    cp -r ./*/*/test/int/. "${INSTALL_DIR}/test/" 2>/dev/null || true
    cp ./fprime-gds.yml "${INSTALL_DIR}/fprime-gds.yml" 2>/dev/null || true
    ;;
  *)
    echo "::error::Unknown platform: ${PLATFORM}"
    exit 1
    ;;
esac

GDS_ARGS="${ZMQ_TRANSPORT} ${GDS_ARGS:-}"

DICT_PATH=$(ls "${INSTALL_DIR}/dict/"*TopologyDictionary.json | head -n 1)

python3 -m venv "${INSTALL_DIR}/venv"
# Install the GDS venv's Python deps. A deployment may stage a requirements.txt
# (alongside fprime-gds.yml) to pin fprime-gds and pull in GDS plugins such as a
# custom framer; relative paths in it (e.g. ./gds-plugin) resolve from the
# artifacts dir. Deployments that stage none just get a plain fprime-gds install.
if [ -f "artifacts/requirements.txt" ]; then
  echo "[INFO] Installing GDS deps from artifacts/requirements.txt"
  ( cd artifacts && "${INSTALL_DIR}/venv/bin/pip" install -r requirements.txt )
else
  "${INSTALL_DIR}/venv/bin/pip" install fprime-gds
fi

echo "[INFO] Soak Setup Complete: ${INSTALL_DIR}"

# The ground service: fprime-gds, or the command the deployment gives (ground-command), which runs
# in the install directory with the soak virtualenv first on PATH.
if [ -n "${GROUND_COMMAND:-}" ]; then
  EXEC_START="/usr/bin/env PATH=${INSTALL_DIR}/venv/bin:/usr/local/bin:/usr/bin:/bin ${GROUND_COMMAND}"
else
  EXEC_START="${INSTALL_DIR}/venv/bin/fprime-gds --no-app --logs ${INSTALL_DIR}/gds-logs --dictionary ${DICT_PATH} ${GDS_ARGS}"
fi

render_unit "${TEMPLATES}/gds.service.template" "$(whoami)" \
  | sed -e "s#__INSTALL_DIR__#${INSTALL_DIR}#g" -e "s#__EXEC_START__#$(escape_sed "${EXEC_START}")#g" \
  | install_unit "" "${SERVICE_NAME}"

start_service "" "${SERVICE_NAME}"
