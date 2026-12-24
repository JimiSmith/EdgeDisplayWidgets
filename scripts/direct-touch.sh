#!/usr/bin/env bash
#
# Let the kiosk read the Edge's touchscreen itself, past the desktop.
#
#   ./scripts/direct-touch.sh on     set it up and restart the kiosk
#   ./scripts/direct-touch.sh off    undo all of it
#
# For compositors that give a screen the focus with every tap on it, such as
# niri: with this a tap reaches the dashboard and nothing else. The kiosk
# ignores the touchscreen while the session is locked, which it learns from
# logind (LockedHint). See "niri" in docs/setup.md.
#
# It writes two files:
#   /etc/udev/rules.d/71-edge-dashboard-touch.rules, with sudo: whoever is
#     logged in at the machine may read this one touchscreen
#   ~/.config/systemd/user/edge-kiosk.service.d/direct-touch.conf

set -euo pipefail

RULE=/etc/udev/rules.d/71-edge-dashboard-touch.rules
DROPIN="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/edge-kiosk.service.d/direct-touch.conf"

log() { printf '\033[1;36m==>\033[0m %s\n' "$*"; }

reload() {
    sudo udevadm control --reload
    sudo udevadm trigger --action=change --subsystem-match=input
    sudo udevadm settle
    systemctl --user daemon-reload
    systemctl --user try-restart edge-kiosk
}

case "${1:-}" in
    on)
        # The controller has a second device that imitates a mouse with the
        # same touches. libinput leaves it out from the next login on.
        sudo tee "$RULE" >/dev/null <<'EOF'
# Written by Edge Dash's scripts/direct-touch.sh, which also removes it.
SUBSYSTEM=="input", KERNEL=="event*", ATTRS{idVendor}=="27c0", ATTRS{idProduct}=="0859", ENV{ID_INPUT_TOUCHSCREEN}=="1", TAG+="uaccess"
SUBSYSTEM=="input", KERNEL=="event*", ATTRS{idVendor}=="27c0", ATTRS{idProduct}=="0859", ENV{ID_INPUT_MOUSE}=="1", ENV{LIBINPUT_IGNORE_DEVICE}="1"
EOF
        mkdir -p "$(dirname "$DROPIN")"
        printf '# Written by scripts/direct-touch.sh\n[Service]\nEnvironment=EDGE_DIRECT_TOUCH=1\n' > "$DROPIN"
        reload
        log "on. What the kiosk says about it:  journalctl --user -u edge-kiosk -b | grep touch:" ;;
    off)
        sudo rm -f "$RULE"
        rm -f "$DROPIN"
        rmdir "$(dirname "$DROPIN")" 2>/dev/null || true
        reload
        log "off, the desktop has the touchscreen again" ;;
    *)
        echo "usage: $0 on|off" >&2
        exit 2 ;;
esac
