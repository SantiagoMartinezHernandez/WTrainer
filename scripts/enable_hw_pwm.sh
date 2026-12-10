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

OVERLAY_LINE="dtoverlay=pwm,pin=12,func=4"
if grep -qE "^[[:space:]]*dtoverlay=pwm(,|$)" "$CONFIG_FILE"; then
    echo "Hardware PWM overlay already present in ${CONFIG_FILE}."
else
    echo "Adding '${OVERLAY_LINE}' to ${CONFIG_FILE}..."
    printf '\n# TrainerBot zero-jitter camera servo hardware PWM on GPIO 12 (Pin 32)\n%s\n' "$OVERLAY_LINE" | sudo tee -a "$CONFIG_FILE" >/dev/null
fi

RULE_FILE="/etc/udev/rules.d/99-pwm.rules"
echo "Installing ${RULE_FILE} so pwm0 is auto-exported and writable by '${SUDO_USER:-$USER}'..."
sudo tee "$RULE_FILE" >/dev/null <<'EOF'
SUBSYSTEM=="pwm", ACTION=="add", KERNEL=="pwmchip*", PROGRAM="/bin/sh -c 'chgrp -R dialout /sys%p && chmod -R 770 /sys%p; [ -e /sys%p/pwm0 ] || echo 0 > /sys%p/export; sleep 0.1; chgrp -R dialout /sys%p/pwm0 && chmod -R 770 /sys%p/pwm0 2>/dev/null || true'"
EOF

sudo usermod -a -G dialout "${SUDO_USER:-$USER}" 2>/dev/null || true
sudo udevadm control --reload-rules && sudo udevadm trigger --subsystem-match=pwm || true

echo "Done! Reboot the Pi once ('sudo reboot') so servo_node switches to zero-jitter hw_pwm."
