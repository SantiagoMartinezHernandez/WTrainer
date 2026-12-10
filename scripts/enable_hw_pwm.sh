#!/usr/bin/env bash
# Enable Raspberry Pi Linux Hardware PWM on GPIO 12 (Pin 32) for zero-jitter camera servo motion.
# Preserves existing I2S overlays (INMP441 mic + MAX98357A speaker on GPIO 18/19/20/21).
set -euo pipefail

CONFIG_FILE=""
for candidate in /boot/firmware/config.txt /boot/config.txt; do
    if [[ -f "$candidate" ]]; then
        CONFIG_FILE="$candidate"
        break
    fi
done

if [[ -z "$CONFIG_FILE" ]]; then
    echo "[ERROR] Could not find /boot/firmware/config.txt or /boot/config.txt" >&2
    exit 1
fi

# Disable onboard 3.5 mm PWM audio (frees Pi hardware PWM0 for GPIO 12 servo; I2S voiceHAT audio stays ON)
if grep -qE "^[[:space:]]*dtparam=audio=on" "$CONFIG_FILE"; then
    echo "Switching dtparam=audio=on -> off in ${CONFIG_FILE} so hardware PWM0 is free for GPIO 12..."
    sudo sed -i -E 's/^[[:space:]]*dtparam=audio=on.*/dtparam=audio=off/' "$CONFIG_FILE"
fi

# Ensure dtoverlay=pwm,pin=12,func=4 sits under an active [all] section
# (Ubuntu 24.04 Pi config.txt ends with [pi5]/[cm4] blocks that ignore unguarded trailing overlays).
OVERLAY_LINE="dtoverlay=pwm,pin=12,func=4"
sudo python3 - "$CONFIG_FILE" "$OVERLAY_LINE" <<'PY'
import pathlib, re, sys

cfg_path = pathlib.Path(sys.argv[1])
overlay_line = sys.argv[2]
lines = cfg_path.read_text(encoding="utf-8").splitlines()

# Remove any existing standalone dtoverlay=pwm lines we might have appended under a wrong section
cleaned = []
section = "all"
already_under_all = False
for line in lines:
    stripped = line.strip()
    m = re.match(r"^\[(.+)\]$", stripped)
    if m:
        section = m.group(1).lower()
        cleaned.append(line)
        continue
    if re.match(r"^dtoverlay=pwm(,|$)", stripped):
        if section == "all":
            already_under_all = True
            cleaned.append(line)
        else:
            print(f"Moving dtoverlay=pwm out of [{section}] section into [all].")
            continue
    else:
        cleaned.append(line)

if not already_under_all:
    if cleaned and cleaned[-1].strip():
        cleaned.append("")
    cleaned.append("[all]")
    cleaned.append("# TrainerBot zero-jitter camera servo hardware PWM on GPIO 12 (Pin 32)")
    cleaned.append(overlay_line)
    print(f"Added '[all]' + '{overlay_line}' to {cfg_path}.")
else:
    print(f"Hardware PWM overlay already active under [all] in {cfg_path}.")

cfg_path.write_text("\n".join(cleaned) + "\n", encoding="utf-8")
PY

# Install systemd one-shot boot helper so pwm0 is reliably exported & writable before touch_launcher starts
PWM_SERVICE="/etc/systemd/system/trainerbot-hw-pwm.service"
echo "Installing ${PWM_SERVICE} to auto-export /sys/class/pwm/pwmchip*/pwm0 at boot..."
sudo tee "$PWM_SERVICE" >/dev/null <<'EOF'
[Unit]
Description=Export Raspberry Pi Hardware PWM0 for TrainerBot Servo
Before=trainerbot-touch.service
After=systemd-udevd.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/bin/bash -c 'for c in /sys/class/pwm/pwmchip*; do [ -e "$c" ] || continue; [ -e "$c/pwm0" ] || echo 0 > "$c/export" 2>/dev/null || true; sleep 0.1; chmod 0666 "$c/pwm0/period" "$c/pwm0/duty_cycle" "$c/pwm0/enable" 2>/dev/null || true; done'

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable trainerbot-hw-pwm.service
sudo systemctl start trainerbot-hw-pwm.service || true

if ls /sys/class/pwm/pwmchip*/pwm0 >/dev/null 2>&1; then
    echo "Hardware PWM channels currently exported:"
    ls -l /sys/class/pwm/pwmchip*/pwm0/duty_cycle
else
    echo "Reboot once ('sudo reboot') to activate '${OVERLAY_LINE}' under [all]."
fi
