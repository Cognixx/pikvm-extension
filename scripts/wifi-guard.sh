#!/bin/bash
# Проверяет связь со шлюзом и восстанавливает Wi-Fi. Запускается таймером раз в минуту.
# GW (адрес шлюза) и CON (имя подключения NetworkManager) заданы в /etc/default/wifi-guard.
set -u

: "${GW:?не задан адрес шлюза}"
: "${CON:?не задано имя подключения}"
FAILS=${FAILS:-/run/wifi-guard.fails}               # очищается при загрузке
REBOOTS=${REBOOTS:-/var/lib/wifi-guard/reboots}     # сохраняется после перезагрузки
MAX_REBOOTS=3

read_count() {
    local value
    value=$(cat "$1" 2>/dev/null)
    [[ $value =~ ^[0-9]+$ ]] && echo "$value" || echo 0
}

log() { logger -t wifi-guard "$1"; }

if ping -c1 -W3 "$GW" >/dev/null 2>&1; then
    rm -f "$FAILS" "$REBOOTS"
    exit 0
fi

n=$(( $(read_count "$FAILS") + 1 ))
echo "$n" > "$FAILS"
log "gateway unreachable, fail #$n"

case $n in
    2|4)
        nmcli connection up "$CON"
        ;;
    6)
        systemctl restart NetworkManager
        ;;
    10)
        reboots=$(read_count "$REBOOTS")
        if (( reboots < MAX_REBOOTS )); then
            echo $(( reboots + 1 )) > "$REBOOTS"
            log "rebooting ($(( reboots + 1 ))/$MAX_REBOOTS)"
            systemctl reboot
        else
            log "reboot limit reached, restarting NetworkManager"
            systemctl restart NetworkManager
            echo 6 > "$FAILS"
        fi
        ;;
esac
exit 0
