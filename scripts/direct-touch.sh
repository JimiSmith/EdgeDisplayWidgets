#!/usr/bin/env bash
#
# Let the kiosk read the Edge's touchscreen itself, past the desktop (niri).
#
#   ./scripts/direct-touch.sh on       give the permission and switch it on
#   ./scripts/direct-touch.sh off      switch it off and take the permission back
#   sudo ./scripts/direct-touch.sh grant | revoke    only the permission
#
# niri gives a screen the focus with every tap on it. With this a tap reaches
# the dashboard and nothing else. The settings window does the same under
# System, Touch, and runs `grant` and `revoke` from here. See "niri" in
# docs/setup.md.
#
# The permission is one udev rule: whoever is logged in at the machine may read
# this one touchscreen. The switch is `display.direct_touch` in the config, set
# through the running backend; EDGE_URL names one that is not on port 8765.

set -euo pipefail

RULE=/etc/udev/rules.d/71-edge-dashboard-touch.rules
SELF="$(readlink -f "$0")"

need_root() {
    if [[ $EUID -ne 0 ]]; then
        echo "$1 needs root:  sudo $SELF $1" >&2
        exit 1
    fi
}

reload() {
    udevadm control --reload
    udevadm trigger --action=change --subsystem-match=input
    udevadm settle
}

switch() {
    curl -fsS -o /dev/null -H 'Content-Type: application/json' -d "{\"enabled\": $1}" \
        "${EDGE_URL:-http://127.0.0.1:8765}/api/touch"
}

case "${1:-}" in
    grant)
        need_root grant
        # The controller has a second device that imitates a mouse with the
        # same touches. libinput leaves it out from the next login on.
        cat > "$RULE" <<'EOF'
# Written by Edge Dash (scripts/direct-touch.sh), which also removes it.
SUBSYSTEM=="input", KERNEL=="event*", ATTRS{idVendor}=="27c0", ATTRS{idProduct}=="0859", ENV{ID_INPUT_TOUCHSCREEN}=="1", TAG+="uaccess"
SUBSYSTEM=="input", KERNEL=="event*", ATTRS{idVendor}=="27c0", ATTRS{idProduct}=="0859", ENV{ID_INPUT_MOUSE}=="1", ENV{LIBINPUT_IGNORE_DEVICE}="1"
EOF
        chmod 644 "$RULE"
        reload ;;
    revoke)
        need_root revoke
        rm -f "$RULE"
        reload
        # The access already given stays on the device file until it is
        # plugged in again, unless it is taken off.
        for device in /sys/class/input/event*; do
            if [[ "$(cat "$device/device/id/vendor" "$device/device/id/product" 2>/dev/null)" == $'27c0\n0859' ]] \
                && command -v setfacl >/dev/null; then
                setfacl -b "/dev/input/${device##*/}"
            fi
        done ;;
    on)
        sudo "$SELF" grant
        switch true
        echo "on. What the kiosk says about it:  journalctl --user -u edge-kiosk -b | grep touch:" ;;
    off)
        switch false
        sudo "$SELF" revoke
        echo "off, the desktop has the touchscreen again" ;;
    *)
        echo "usage: $0 on|off|grant|revoke" >&2
        exit 2 ;;
esac
