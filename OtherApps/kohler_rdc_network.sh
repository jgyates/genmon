#!/bin/bash
# -------------------------------------------------------------------------------
#    FILE: kohler_rdc_network.sh
# PURPOSE: Sets up a Raspberry Pi (or other Linux computer with NetworkManager
#          and nftables) so a Kohler (Rehlko) RDC2 controller's connection to
#          the Kohler cloud (TCP port 5253) goes to genmon, without changes to
#          the router. The Pi sits on the cable between the controller and the
#          network, in one of two modes:
#
#          bridge  The Pi joins its network port (uplink) and a second
#                  Ethernet port (controller port, for example a USB adapter)
#                  in a bridge. The controller stays on the home network and
#                  gets its address from the router as before. Needs two
#                  Ethernet ports; Wi-Fi can not be the uplink of a bridge.
#
#          routed  The controller port is a small network of its own: the Pi
#                  gives the controller an address and passes its traffic on
#                  through the uplink (NetworkManager "shared" mode). The
#                  uplink can be Wi-Fi, so one Ethernet port is enough.
#
#          In both modes an nftables rule sends the controller's connections
#          to TCP port 5253 to genmon on this computer (REDIRECT, so genmon
#          learns the cloud address the controller was connecting to). The
#          rule is applied again at each start by a systemd unit
#          (genmon-kohler-rdc.service). While the Pi is off the controller can
#          not reach the Kohler cloud.
#
#          Based on the bridge script by the genmon project's Kohler testers.
#
#   USAGE: sudo bash kohler_rdc_network.sh <options>
#            -b            set up bridge mode
#            -r            set up routed mode
#            -x            remove the setup (network back as before)
#            -s            show the setup and its state
#            -i <device>   the controller port (default: the Ethernet device
#                          that is not the uplink)
#            -u <device>   the uplink (default: the device of the default route)
#            -p <port>     genmon's port (setting kohler_rdc_port, default 5253)
#            -t <minutes>  remove the setup again after <minutes> unless -k is
#                          run before then (for setting up over the network:
#                          if the connection is lost, the setup undoes itself)
#            -k            keep the setup (cancels -t)
#            -h            this help
#
#  AUTHOR: Jason G Yates
#    DATE: 20-Dec-2026
#
# MODIFICATIONS:
# -------------------------------------------------------------------------------

set -u
# keep going when the terminal goes away: moving the uplink to the bridge
# drops a network (ssh) connection to this computer for a moment
trap '' HUP PIPE

STATE_FILE="/etc/default/genmon-kohler-rdc"
UNIT_NAME="genmon-kohler-rdc.service"
UNIT_FILE="/etc/systemd/system/${UNIT_NAME}"
REVERT_UNIT="genmon-kohler-rdc-revert"
NFT_TABLE="genmon_kohler_rdc"
BRIDGE="br-genmon"
BRIDGE_PROFILE="genmon-kohler-bridge"
PORT_PROFILE_PREFIX="genmon-kohler-port-"
ROUTED_PROFILE="genmon-kohler-routed"
RDC_PORT=5253
NFT="/usr/sbin/nft"

mode=""
action=""
controller_if=""
uplink_if=""
genmon_port="${RDC_PORT}"
revert_minutes=""
uplink_profile=""

# ------------------------------------------------------------------------------
if [[ -t 1 ]]; then
  G=$(printf '\033[32m'); R=$(printf '\033[31m'); Y=$(printf '\033[33m'); N=$(printf '\033[0m')
else
  G=""; R=""; Y=""; N=""
fi

pass() { echo "${G}OK${N}    $1"; }
warn() { echo "${Y}NOTE${N}  $1"; }
fail() { echo "${R}ERROR${N} $1"; }
step() { echo; echo "${G}== $1${N}"; }
die()  { fail "$1"; exit 1; }

# ------------------------------------------------------------------------------
printhelp() {
  sed -n '/^#   USAGE:/,/^#  AUTHOR:/p' "$0" | sed -e '$d' -e 's/^#//'
}

# ------------------------------------------------------------------------------
parse_command_line() {
  local opt
  if [[ $# -eq 0 ]]; then
    printhelp
    exit 1
  fi
  while getopts "brxsi:u:p:t:kh" opt; do
    case ${opt} in
      b) mode="bridge"; action="setup" ;;
      r) mode="routed"; action="setup" ;;
      x) action="remove" ;;
      s) action="status" ;;
      i) controller_if="${OPTARG}" ;;
      u) uplink_if="${OPTARG}" ;;
      p) genmon_port="${OPTARG}" ;;
      t) revert_minutes="${OPTARG}" ;;
      k) action="keep" ;;
      h) printhelp; exit 0 ;;
      *) printhelp; exit 1 ;;
    esac
  done
  # internal: the systemd unit applies and removes the rule
  shift $((OPTIND - 1))
  if [[ $# -gt 0 ]]; then
    case "$1" in
      apply-rule|remove-rule) action="$1" ;;
      *) die "Unknown argument: $1" ;;
    esac
  fi
  [[ -n "${action}" ]] || { printhelp; exit 1; }
  [[ "${genmon_port}" =~ ^[0-9]+$ ]] || die "The port must be a number: ${genmon_port}"
  if [[ -n "${revert_minutes}" && ! "${revert_minutes}" =~ ^[0-9]+$ ]]; then
    die "The minutes for -t must be a number: ${revert_minutes}"
  fi
}

# ------------------------------------------------------------------------------
check_system() {
  [[ $EUID -eq 0 ]] || die "Run as root (sudo)"
  [[ "$(uname -s)" == "Linux" ]] || die "Linux is needed"
  command -v nmcli > /dev/null || die "NetworkManager (nmcli) is needed"
  systemctl is-active --quiet NetworkManager || die "NetworkManager is not running"
  [[ -x "${NFT}" ]] || die "nftables is needed: sudo apt install nftables"
}

# ------------------------------------------------------------------------------
# the state of the setup: MODE, CONTROLLER_IF, UPLINK_IF, UPLINK_PROFILE, PORT
load_state() {
  MODE="" CONTROLLER_IF="" UPLINK_IF="" UPLINK_PROFILE="" PORT="${RDC_PORT}"
  if [[ -f "${STATE_FILE}" ]]; then
    # shellcheck source=/dev/null
    . "${STATE_FILE}"
  fi
}

save_state() {
  cat > "${STATE_FILE}" << EOF
# written by kohler_rdc_network.sh, do not edit
MODE="${mode}"
CONTROLLER_IF="${controller_if}"
UPLINK_IF="${uplink_if}"
UPLINK_PROFILE="${uplink_profile}"
PORT="${genmon_port}"
EOF
}

# ------------------------------------------------------------------------------
default_route_device() {
  ip -4 route show default | awk '{for (i = 1; i < NF; i++) if ($i == "dev") {print $(i + 1); exit}}'
}

device_type() {
  nmcli -g GENERAL.TYPE device show "$1" 2> /dev/null
}

active_profile() {
  nmcli -g GENERAL.CONNECTION device show "$1" 2> /dev/null
}

# ------------------------------------------------------------------------------
choose_devices() {
  step "Network devices"
  if [[ -z "${uplink_if}" ]]; then
    uplink_if=$(default_route_device)
    [[ -n "${uplink_if}" ]] || die "No default route: give the uplink with -u"
  fi
  [[ -n "$(device_type "${uplink_if}")" ]] || die "No device ${uplink_if}"
  pass "Uplink: ${uplink_if} ($(device_type "${uplink_if}"))"

  if [[ -z "${controller_if}" ]]; then
    local candidates
    candidates=$(nmcli -t -f DEVICE,TYPE device | awk -F: -v up="${uplink_if}" '$2 == "ethernet" && $1 != up {print $1}')
    [[ -n "${candidates}" ]] || die "No second Ethernet device found for the controller port (plug in the adapter, or give it with -i)"
    [[ $(wc -l <<< "${candidates}") -eq 1 ]] || die "More than one possible controller port ($(tr '\n' ' ' <<< "${candidates}")): choose one with -i"
    controller_if="${candidates}"
  fi
  [[ "${controller_if}" != "${uplink_if}" ]] || die "The controller port and the uplink must be different devices"
  [[ "$(device_type "${controller_if}")" == "ethernet" ]] || die "The controller port ${controller_if} must be an Ethernet device"
  pass "Controller port: ${controller_if}"

  if [[ "${mode}" == "bridge" && "$(device_type "${uplink_if}")" != "ethernet" ]]; then
    die "Bridge mode needs an Ethernet uplink (Wi-Fi can not be bridged): use routed mode (-r)"
  fi
}

# ------------------------------------------------------------------------------
setup_bridge() {
  step "Bridge ${BRIDGE}"
  local mac
  mac=$(cat "/sys/class/net/${uplink_if}/address")
  # the bridge keeps the uplink's MAC address, so the router gives this
  # computer the same IP address as before
  nmcli connection add type bridge con-name "${BRIDGE_PROFILE}" ifname "${BRIDGE}" \
    bridge.stp no bridge.mac-address "${mac}" ipv4.method auto ipv6.method auto \
    connection.autoconnect yes connection.autoconnect-priority 100 > /dev/null ||
    die "Creating the bridge failed"
  pass "Bridge profile ${BRIDGE_PROFILE} (MAC ${mac})"
  local dev
  for dev in "${uplink_if}" "${controller_if}"; do
    nmcli connection add type ethernet con-name "${PORT_PROFILE_PREFIX}${dev}" ifname "${dev}" \
      port-type bridge controller "${BRIDGE}" connection.autoconnect yes \
      connection.autoconnect-priority 100 > /dev/null 2>&1 ||
      nmcli connection add type ethernet con-name "${PORT_PROFILE_PREFIX}${dev}" ifname "${dev}" \
        slave-type bridge master "${BRIDGE}" connection.autoconnect yes \
        connection.autoconnect-priority 100 > /dev/null ||
      die "Adding ${dev} to the bridge failed"
    pass "Port ${dev}"
  done
  if [[ -n "${uplink_profile}" ]]; then
    # the old profile would take the uplink back at the next start
    nmcli connection modify "${uplink_profile}" connection.autoconnect no
    pass "Profile '${uplink_profile}' of ${uplink_if} no longer starts by itself (put back by -x)"
  fi
  warn "Switching ${uplink_if} to the bridge: a network connection to this computer drops for a moment"
  nmcli connection up "${BRIDGE_PROFILE}" > /dev/null || die "Starting the bridge failed"
  nmcli connection up "${PORT_PROFILE_PREFIX}${uplink_if}" > /dev/null || die "Starting port ${uplink_if} failed"
  nmcli connection up "${PORT_PROFILE_PREFIX}${controller_if}" > /dev/null || warn "Port ${controller_if} is not up yet (no cable?)"
  wait_for_address "${BRIDGE}"
}

# ------------------------------------------------------------------------------
setup_routed() {
  step "Routed network on ${controller_if}"
  nmcli connection add type ethernet con-name "${ROUTED_PROFILE}" ifname "${controller_if}" \
    ipv4.method shared ipv6.method disabled connection.autoconnect yes \
    connection.autoconnect-priority 100 > /dev/null ||
    die "Creating the routed network failed"
  pass "Profile ${ROUTED_PROFILE}: the controller gets an address from this computer"
  if ! nmcli connection up "${ROUTED_PROFILE}" > /dev/null 2>&1; then
    warn "${controller_if} is not up yet (no cable?): it starts when the controller is connected"
  fi
}

# ------------------------------------------------------------------------------
wait_for_address() {
  local _ address=""
  for _ in $(seq 1 30); do
    address=$(ip -4 -br addr show "$1" 2> /dev/null | awk '{print $3}')
    [[ -n "${address}" ]] && break
    sleep 1
  done
  if [[ -n "${address}" ]]; then
    pass "$1 address: ${address}"
  else
    warn "$1 has no IPv4 address yet"
  fi
}

# ------------------------------------------------------------------------------
# the nftables rule: connections from the controller port to TCP port 5253
# go to genmon on this computer
apply_rule() {
  load_state
  [[ -n "${MODE}" ]] || die "Not set up"
  remove_rule
  if [[ "${MODE}" == "routed" ]]; then
    "${NFT}" -f - << EOF || die "Adding the nftables rule failed"
table ip ${NFT_TABLE} {
  chain prerouting {
    type nat hook prerouting priority dstnat; policy accept;
    iifname "${CONTROLLER_IF}" tcp dport ${RDC_PORT} redirect to :${PORT}
  }
}
EOF
  else
    local mac="" _
    # at boot NetworkManager may not have made the bridge yet
    for _ in $(seq 1 60); do
      mac=$(cat "/sys/class/net/${BRIDGE}/address" 2> /dev/null) && break
      sleep 1
    done
    [[ -n "${mac}" ]] || die "No bridge ${BRIDGE}"
    # bridged packets do not pass the IP stack: the bridge rule hands the
    # controller's port 5253 packets to this computer, the IP rule redirects
    # them to genmon
    "${NFT}" -f - << EOF || die "Adding the nftables rules failed"
table bridge ${NFT_TABLE} {
  chain prerouting {
    type filter hook prerouting priority dstnat; policy accept;
    iifname "${CONTROLLER_IF}" ether type ip tcp dport ${RDC_PORT} meta pkttype set host ether daddr set ${mac}
  }
}
table ip ${NFT_TABLE} {
  chain prerouting {
    type nat hook prerouting priority dstnat; policy accept;
    iifname "${BRIDGE}" tcp dport ${RDC_PORT} fib daddr type != local redirect to :${PORT}
  }
}
EOF
  fi
  echo "nftables rule applied (${MODE}, ${CONTROLLER_IF} TCP ${RDC_PORT} -> port ${PORT})"
}

remove_rule() {
  "${NFT}" delete table ip "${NFT_TABLE}" 2> /dev/null
  "${NFT}" delete table bridge "${NFT_TABLE}" 2> /dev/null
  return 0
}

# ------------------------------------------------------------------------------
install_unit() {
  step "systemd unit ${UNIT_NAME}"
  local script
  script=$(readlink -f "$0")
  cat > "${UNIT_FILE}" << EOF
# written by kohler_rdc_network.sh: sends the Kohler RDC2 controller's
# connection to the Kohler cloud to genmon (see the script)
[Unit]
Description=genmon: Kohler RDC2 connection to genmon
After=NetworkManager.service network-online.target
Wants=network-online.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/bin/bash ${script} apply-rule
ExecStop=/bin/bash ${script} remove-rule

[Install]
WantedBy=multi-user.target
EOF
  systemctl daemon-reload
  systemctl enable --now "${UNIT_NAME}" > /dev/null 2>&1 || die "Starting ${UNIT_NAME} failed"
  pass "${UNIT_NAME} enabled (it runs this script from ${script}: keep it there)"
}

# ------------------------------------------------------------------------------
schedule_revert() {
  [[ -n "${revert_minutes}" ]] || return 0
  step "Automatic undo"
  systemctl stop "${REVERT_UNIT}.timer" > /dev/null 2>&1
  systemd-run --quiet --unit "${REVERT_UNIT}" --on-active="${revert_minutes}m" \
    /bin/bash "$(readlink -f "$0")" -x || die "Scheduling the undo failed"
  pass "The setup is removed again in ${revert_minutes} minutes unless you run: sudo bash $0 -k"
}

keep_setup() {
  check_system
  if systemctl is-active --quiet "${REVERT_UNIT}.timer"; then
    systemctl stop "${REVERT_UNIT}.timer"
    pass "Automatic undo cancelled: the setup stays"
  else
    warn "No automatic undo was scheduled"
  fi
}

# ------------------------------------------------------------------------------
setup() {
  check_system
  load_state
  [[ -z "${MODE}" ]] || die "Already set up (${MODE} mode): remove it first with -x"
  choose_devices
  uplink_profile=$(active_profile "${uplink_if}")
  save_state
  schedule_revert
  if [[ "${mode}" == "bridge" ]]; then
    setup_bridge
  else
    setup_routed
  fi
  install_unit
  show_status
  echo
  echo "Set up. In genmon: Controller Type kohler_rdc, Kohler RDC Port ${genmon_port}."
}

# ------------------------------------------------------------------------------
# Give the controller port a profile again if it has none. NetworkManager
# makes its own "Wired connection N" for a port without a profile only at
# start, so after a restart with the setup in place the port would otherwise
# stay without one until the next restart. Like NetworkManager's own, the new
# profile is kept in memory only (DHCP, starts by itself).
restore_controller_profile() {
  [[ -n "${CONTROLLER_IF}" ]] || return 0
  [[ -n "$(device_type "${CONTROLLER_IF}")" ]] || return 0 # unplugged
  if [[ -n "$(nmcli -g CONNECTIONS.AVAILABLE-CONNECTIONS device show "${CONTROLLER_IF}" 2> /dev/null)" ]]; then
    return 0
  fi
  local number=1
  while nmcli -g NAME connection show | grep -qx "Wired connection ${number}"; do
    number=$((number + 1))
  done
  local name="Wired connection ${number}"
  if nmcli connection add type ethernet ifname "${CONTROLLER_IF}" con-name "${name}" \
    connection.autoconnect yes save no > /dev/null 2>&1; then
    pass "Profile '${name}' of ${CONTROLLER_IF} back in use"
  else
    warn "${CONTROLLER_IF} has no profile: it gets one at the next restart"
  fi
}

# ------------------------------------------------------------------------------
remove() {
  check_system
  load_state
  step "Removing the setup"
  if systemctl list-unit-files "${UNIT_NAME}" > /dev/null 2>&1 && [[ -f "${UNIT_FILE}" ]]; then
    systemctl disable --now "${UNIT_NAME}" > /dev/null 2>&1
    rm -f "${UNIT_FILE}"
    systemctl daemon-reload
    pass "${UNIT_NAME} removed"
  fi
  remove_rule
  pass "nftables rules removed"
  local profile
  for profile in "${ROUTED_PROFILE}" "${BRIDGE_PROFILE}" $(nmcli -g NAME connection show | grep "^${PORT_PROFILE_PREFIX}"); do
    if nmcli -g NAME connection show | grep -qx "${profile}"; then
      nmcli connection delete "${profile}" > /dev/null && pass "Profile ${profile} removed"
    fi
  done
  # bridge mode took the uplink from its own profile: give it back (routed
  # mode does not touch the uplink)
  if [[ "${MODE}" == "bridge" && -n "${UPLINK_PROFILE}" ]] &&
    nmcli -g NAME connection show | grep -qx "${UPLINK_PROFILE}"; then
    nmcli connection modify "${UPLINK_PROFILE}" connection.autoconnect yes
    nmcli connection up "${UPLINK_PROFILE}" > /dev/null || warn "Starting '${UPLINK_PROFILE}' failed"
    pass "Profile '${UPLINK_PROFILE}' of ${UPLINK_IF} back in use"
    wait_for_address "${UPLINK_IF}"
  fi
  restore_controller_profile
  if systemctl is-active --quiet "${REVERT_UNIT}.timer"; then
    systemctl stop "${REVERT_UNIT}.timer"
  fi
  rm -f "${STATE_FILE}"
  pass "Removed: the controller connects straight to the Kohler cloud again"
}

# ------------------------------------------------------------------------------
show_status() {
  load_state
  step "Status"
  if [[ -z "${MODE}" ]]; then
    echo "Not set up"
    return 0
  fi
  echo "Mode:            ${MODE}"
  echo "Controller port: ${CONTROLLER_IF}"
  echo "Uplink:          ${UPLINK_IF}"
  echo "genmon port:     ${PORT}"
  echo "Unit:            $(systemctl is-active "${UNIT_NAME}" 2> /dev/null)"
  if systemctl is-active --quiet "${REVERT_UNIT}.timer"; then
    echo "Automatic undo:  scheduled (cancel with -k)"
  fi
  echo
  nmcli -f DEVICE,TYPE,STATE,CONNECTION device status | grep -E "DEVICE|${CONTROLLER_IF}|${UPLINK_IF}|${BRIDGE}"
  echo
  ip -4 -br addr show | grep -E "${CONTROLLER_IF}|${UPLINK_IF}|${BRIDGE}"
  echo
  if [[ $EUID -eq 0 ]]; then
    "${NFT}" list table ip "${NFT_TABLE}" 2> /dev/null | grep -E "redirect" | sed 's/^\s*/rule: /'
    "${NFT}" list table bridge "${NFT_TABLE}" 2> /dev/null | grep -E "pkttype" | sed 's/^\s*/rule: /'
  fi
  if command -v ss > /dev/null; then
    if ss -ltn "sport = :${PORT}" | grep -q LISTEN; then
      pass "genmon is listening on port ${PORT}"
    else
      warn "Nothing is listening on port ${PORT}: is genmon running with Controller Type kohler_rdc?"
    fi
  fi
}

# ------------------------------------------------------------------------------
main() {
  parse_command_line "$@"
  case "${action}" in
    setup) setup ;;
    remove) remove ;;
    status) show_status ;;
    keep) keep_setup ;;
    apply-rule) check_system; apply_rule ;;
    remove-rule) check_system; remove_rule ;;
  esac
}

main "$@"
