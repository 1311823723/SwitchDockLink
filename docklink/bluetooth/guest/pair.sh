#!/bin/bash
set -euo pipefail
cd /run/nsbt
export PYTHONPATH=/opt/nu
[[ "$1" =~ ^[0-9a-f]{4}:[0-9a-f]{4}$ ]] || exit 2
if lsusb -d "$1"; then exit 3; fi
mapfile -t ids < <(timeout 6 usbip list -r 10.0.2.2 | awk -v hw="($1)" \
    'index(tolower($0),hw) && $1 ~ /^[0-9]+-[0-9]+:$/ {sub(/:$/,"",$1); print $1}')
[[ "${#ids[@]}" == 1 ]] || exit 4
release() {
    port=$(usbip port | awk -v hw="($1)" '/Port [0-9]+:/{p=$2; sub(":","",p)}
        index(tolower($0),hw){print p; exit}')
    if [[ "$port" =~ ^[0-9]+$ ]]; then usbip detach -p "$port"; fi
}
trap 'release "$1"' EXIT
timeout 12 usbip attach -r 10.0.2.2 -b "${ids[0]}"
sleep 1
lsusb -d "$1"
rfkill unblock bluetooth
timeout --foreground -k 4 1300 python3 -u gamepad.py "$1"
