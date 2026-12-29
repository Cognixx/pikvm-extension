#!/bin/bash
# Добавляет в CSV одну строку с показателями PiKVM. Запускается таймером раз в 10 минут.
# hid_checksum, hid_short и wifi_guard: число строк в журнале за последние 10 минут.
set -u
export LC_ALL=C

FILE=${STATS_CSV:-/var/log/kvm-stats.csv}
SINCE='10 min ago'
HEADER=ts,uptime_s,load1,mem_avail_mb,swap_used_mb,temp_c,cpu_idle_pct,throttled
HEADER+=,hid_checksum,hid_short,wifi_guard,wifi_dbm,kvmd,health,display,netbird,gw_ms

active() { systemctl is-active --quiet "$1" && echo 1 || echo 0; }
count() { grep -c "$1" <<< "$2"; }

[ -s "$FILE" ] || echo "$HEADER" > "$FILE"

kvmd_log=$(journalctl -u kvmd --since "$SINCE" --no-pager -o cat)
guard_log=$(journalctl -t wifi-guard --since "$SINCE" --no-pager -o cat)

row=(
    "$(date -Iseconds)"
    "$(cut -d. -f1 /proc/uptime)"
    "$(cut -d' ' -f1 /proc/loadavg)"
    "$(awk '/^MemAvailable/{print int($2 / 1024)}' /proc/meminfo)"
    "$(awk '/^SwapTotal/{t=$2} /^SwapFree/{f=$2} END{print int((t - f) / 1024)}' /proc/meminfo)"
    "$(awk '{printf "%.1f", $1 / 1000}' /sys/class/thermal/thermal_zone0/temp)"
    "$(vmstat 5 2 | awk 'END{print $15}')"
    "$(vcgencmd get_throttled | cut -d= -f2)"
    "$(count 'Invalid response checksum' "$kvmd_log")"
    "$(count 'Too short response' "$kvmd_log")"
    "$(count 'unreachable' "$guard_log")"
    "$(awk '/wlan0:/{print int($4)}' /proc/net/wireless)"
    "$(active kvmd)"
    "$(active pikvm-health)"
    "$(active pikvm-display)"
    "$(active netbird)"
    "$(ping -c3 -q -W2 "${GW:?не задан адрес шлюза}" 2>/dev/null | awk -F/ '/^rtt/{print $5}')"
)
(IFS=,; echo "${row[*]}") >> "$FILE"
