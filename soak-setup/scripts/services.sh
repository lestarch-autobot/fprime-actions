#!/usr/bin/env bash
#
# Sourced by setup.sh and deploy.sh: systemd calls for the chosen service scope.
#   system (default): units in /etc/systemd/system, managed with sudo.
#   user:             units in ~/.config/systemd/user of the service user, managed with
#                     `systemctl --user`. No sudo; the user needs lingering
#                     (`loginctl enable-linger`) for the services to outlive the login.
# Each function takes the command prefix of its host first: "" locally, "ssh <host>" remotely.

SERVICE_SCOPE="${SERVICE_SCOPE:-system}"
case "${SERVICE_SCOPE}" in
  system) SCTL="sudo systemctl"; JCTL="sudo journalctl"; UNIT_DIR="/etc/systemd/system"; WANTED_BY="multi-user.target" ;;
  user)   SCTL="systemctl --user"; JCTL="journalctl --user"; UNIT_DIR="\$HOME/.config/systemd/user"; WANTED_BY="default.target" ;;
  *) echo "::error::Unknown service-scope: ${SERVICE_SCOPE} (system or user)"; exit 1 ;;
esac

# A CI runner that is itself a system service has no user session: name the user's runtime directory, where
# `systemctl --user` finds the bus of the lingering user
HOST_ENV=""
if [ "${SERVICE_SCOPE}" = user ]; then
  # shellcheck disable=SC2016  # expanded on the host of the command
  HOST_ENV='export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"; '
fi

# on <prefix> <command>: run the command on the host
on() { local prefix="$1"; shift; if [ -z "${prefix}" ]; then bash -c "${HOST_ENV}$*"; else ${prefix} "${HOST_ENV}$*"; fi; }

# render_unit <template> <user>: the unit file on stdout, still holding the __NAME__ fields of its caller
render_unit() {
  if [ "${SERVICE_SCOPE}" = user ]; then
    sed -e '/^User=/d' -e "s#__WANTED_BY__#${WANTED_BY}#g" "$1"
  else
    sed -e "s#__SERVICE_USER__#$2#g" -e "s#__WANTED_BY__#${WANTED_BY}#g" "$1"
  fi
}

# install_unit <prefix> <service>: install the unit file read from stdin
install_unit() {
  if [ "${SERVICE_SCOPE}" = user ]; then
    on "$1" "mkdir -p ${UNIT_DIR} && cat > ${UNIT_DIR}/$2.service"
  else
    on "$1" "sudo tee ${UNIT_DIR}/$2.service >/dev/null"
  fi
}

# stop_service <prefix> <service>: stop and disable it; no error when it does not exist
stop_service() { on "$1" "${SCTL} disable --now $2 2>/dev/null || true"; }

# start_service <prefix> <service>: enable, start, and report; non-zero when it is not active
start_service() {
  on "$1" "${SCTL} daemon-reload && ${SCTL} enable --now $2"
  if on "$1" "${SCTL} is-active --quiet $2"; then
    echo "[INFO] $2 is active"
    return 0
  fi
  echo "::error::$2 failed to start"
  on "$1" "${SCTL} status $2 --no-pager -l" || true
  on "$1" "${JCTL} -u $2 --no-pager -n 40" || true
  return 1
}

# escape_sed <text>: the text as a sed replacement with # as the delimiter
escape_sed() { printf '%s' "$1" | sed -e 's/[\\&#]/\\&/g'; }
