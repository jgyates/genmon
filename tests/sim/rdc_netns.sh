#!/bin/bash
# -------------------------------------------------------------------------------
#    FILE: rdc_netns.sh
# PURPOSE: Test helper: makes a computer's spare Ethernet port (for example a
#          USB adapter) act as a Kohler RDC2 controller for testing
#          OtherApps/kohler_rdc_network.sh. The port is moved into a network
#          namespace of its own (named rdc), so the simulated controller
#          (tests/sim/rdcsim.py rdc) has no other way out than that cable,
#          like a real controller. Its address comes from DHCP on the cable:
#          from the router through the genmon computer's bridge, or from the
#          genmon computer in routed mode.
#
#          Only for test computers: not needed to run genmon.
#
#   USAGE: sudo bash rdc_netns.sh up <device>
#              the device leaves NetworkManager and moves to the namespace
#          sudo bash rdc_netns.sh run <command ...>
#              run a command in the namespace (as the user who ran sudo), e.g.
#              sudo bash rdc_netns.sh run python3 tests/sim/rdcsim.py rdc
#                  --capture tests/sim/captures/kohler_rdc_standby.json
#                  --host 203.0.113.10 --loop
#          sudo bash rdc_netns.sh status
#          sudo bash rdc_netns.sh down
#              everything back as before
#
#  AUTHOR: Jason G Yates
#    DATE: 20-Dec-2026
#
# MODIFICATIONS:
# -------------------------------------------------------------------------------

set -u

NS="rdc"
STATE="/run/rdc_netns.device"
PIDFILE="/run/rdc_netns.dhclient.pid"
LEASES="/run/rdc_netns.dhclient.leases"

die() { echo "ERROR: $1"; exit 1; }

[[ $EUID -eq 0 ]] || die "run with sudo"

case "${1:-}" in
  up)
    device="${2:-}"
    [[ -n "${device}" ]] || die "give the device, e.g. eth1"
    ip netns list | grep -qw "${NS}" && die "namespace ${NS} exists: run down first"
    [[ -e "/sys/class/net/${device}" ]] || die "no device ${device}"
    echo "${device}" > "${STATE}"
    nmcli device set "${device}" managed no 2> /dev/null
    ip netns add "${NS}"
    # the namespace's own resolv.conf (dhclient writes it), not the host's
    mkdir -p "/etc/netns/${NS}"
    : > "/etc/netns/${NS}/resolv.conf"
    ip link set "${device}" netns "${NS}" || die "moving ${device} failed"
    ip netns exec "${NS}" ip link set lo up
    ip netns exec "${NS}" ip link set "${device}" up
    echo "waiting for a DHCP address on ${device}..."
    ip netns exec "${NS}" dhclient -1 -pf "${PIDFILE}" -lf "${LEASES}" "${device}" ||
      echo "no DHCP answer yet (is the cable connected and the other side set up?)"
    # dhclient-script replaces resolv.conf by renaming a new file over it,
    # which fails on the file ip netns exec mounts: take the name servers
    # from the lease instead
    servers=$(grep -o 'domain-name-servers [^;]*' "${LEASES}" 2> /dev/null | tail -1 |
      cut -d' ' -f2- | tr -d ',')
    for server in ${servers}; do
      echo "nameserver ${server}"
    done > "/etc/netns/${NS}/resolv.conf"
    ip netns exec "${NS}" ip -4 -br addr show "${device}"
    ip netns exec "${NS}" ip -4 route show default
    ;;
  run)
    shift
    [[ $# -gt 0 ]] || die "give a command"
    if [[ -n "${SUDO_USER:-}" ]]; then
      exec ip netns exec "${NS}" sudo -u "${SUDO_USER}" "$@"
    fi
    exec ip netns exec "${NS}" "$@"
    ;;
  status)
    ip netns list | grep -qw "${NS}" || { echo "not up"; exit 0; }
    ip netns exec "${NS}" ip -4 -br addr show
    ip netns exec "${NS}" ip -4 route show
    ;;
  down)
    if [[ -f "${PIDFILE}" ]]; then
      kill "$(cat "${PIDFILE}")" 2> /dev/null
      rm -f "${PIDFILE}"
    fi
    rm -f "${LEASES}"
    # a physical device goes back to the host when the namespace is deleted
    ip netns del "${NS}" 2> /dev/null
    rm -rf "/etc/netns/${NS}"
    if [[ -f "${STATE}" ]]; then
      device=$(cat "${STATE}")
      sleep 1
      nmcli device set "${device}" managed yes 2> /dev/null
      rm -f "${STATE}"
      echo "${device} is back"
    fi
    ;;
  *)
    sed -n '/^#   USAGE:/,/^#  AUTHOR:/p' "$0" | sed -e '$d' -e 's/^#//'
    exit 1
    ;;
esac
