#!/usr/bin/env python3
"""Plug-and-play capacitive touch button launcher for TrainerBot (Raspberry Pi).

Reads a 3-pin TTP223 capacitive touch sensor:
  - VDD -> Pi Pin 17 (3.3V)   [use 3.3V so OUT stays Pi-safe 3.3V logic]
  - GND -> Pi Pin 25 (GND)
  - OUT -> Pi Pin 11 (GPIO 17)

Behavior:
  - Short tap when idle: plays chime (+ synth entrance if `--entrance`) & starts `scripts/start_bot_auto.sh`
  - Long hold (>= 3.0s) when idle: Easter Egg! plays Final Countdown `--synth` & starts `scripts/start_bot_auto.sh`
  - Long hold (>= 3.0s) while running: runs `scripts/stop_system.sh` (stops nodes & LiDAR)
"""

import argparse
import math
import os
import re
import shutil
import signal
import socket
import struct
import subprocess
import sys
import time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_DIR = os.path.dirname(SCRIPT_DIR)
LOG_PATH = "/tmp/trainerbot_touch_launch.log"


def _resolve_alsa_device(requested: str = "auto") -> str:
    req = requested.strip()
    if req and req.lower() != "auto":
        return req
    try:
        res = subprocess.run(["aplay", "-l"], capture_output=True, text=True, timeout=3)
        for line in res.stdout.splitlines():
            m = re.match(r"^card\s+(\d+):", line, re.IGNORECASE)
            if not m:
                continue
            card_num = m.group(1)
            lower = line.lower()
            if any(k in lower for k in ("googlevoicehat", "voicehat", "sndrpigooglevoi", "max98357", "i2s")):
                return f"plughw:{card_num},0"
    except Exception:
        pass
    return "default"


def _play_chime(notes: list[tuple[float, float]], alsa_device: str) -> None:
    if not shutil.which("aplay"):
        return
    rate = 24000
    frames = bytearray()
    for freq_hz, dur_s in notes:
        total = int(rate * dur_s)
        fade = max(1, int(rate * 0.015))
        for i in range(total):
            env = min(1.0, i / fade, (total - i) / fade)
            val = math.sin(2.0 * math.pi * freq_hz * i / rate) if freq_hz > 0 else 0.0
            frames.extend(struct.pack("<h", int(max(-32767, min(32767, val * env * 12000)))))
    try:
        subprocess.run(
            ["aplay", "-q", "-D", alsa_device, "-f", "S16_LE", "-r", str(rate), "-c", "1", "-t", "raw"],
            input=bytes(frames), timeout=5,
        )
    except Exception:
        pass


def _ports_ready(ports: tuple[int, ...] = (1880, 9090)) -> bool:
    for port in ports:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.15):
                pass
        except OSError:
            return False
    return True


class TouchButtonReader:
    """Reads digital HIGH/LOW state from a Pi GPIO pin across Ubuntu 24.04 backends."""

    def __init__(self, pin: int):
        self.pin = pin
        self._backend = None
        self._dev = None
        self._chip = None

        try:
            from gpiozero import DigitalInputDevice
            self._dev = DigitalInputDevice(pin, pull_up=False)
            self._backend = "gpiozero"
            return
        except Exception:
            pass

        try:
            import lgpio
            self._chip = lgpio.gpiochip_open(0)
            lgpio.gpio_claim_input(self._chip, pin)
            self._lgpio = lgpio
            self._backend = "lgpio"
            return
        except Exception:
            pass

        try:
            import RPi.GPIO as GPIO
            GPIO.setmode(GPIO.BCM)
            GPIO.setup(pin, GPIO.IN, pull_up_down=GPIO.PUD_DOWN)
            self._gpio = GPIO
            self._backend = "rpi_gpio"
            return
        except Exception as exc:
            raise RuntimeError(
                f"Cannot open GPIO{pin}. Install python3-gpiozero or python3-lgpio, and ensure user is in `gpio` group: {exc}"
            ) from exc

    @property
    def backend_name(self) -> str:
        return str(self._backend)

    def is_pressed(self) -> bool:
        if self._backend == "gpiozero":
            return bool(self._dev.value)
        if self._backend == "lgpio":
            return bool(self._lgpio.gpio_read(self._chip, self.pin))
        if self._backend == "rpi_gpio":
            return bool(self._gpio.input(self.pin))
        return False

    def close(self) -> None:
        try:
            if self._backend == "gpiozero" and self._dev is not None:
                self._dev.close()
            elif self._backend == "lgpio" and self._chip is not None:
                self._lgpio.gpiochip_close(self._chip)
            elif self._backend == "rpi_gpio":
                self._gpio.cleanup(self.pin)
        except Exception:
            pass


def main() -> int:
    parser = argparse.ArgumentParser(description="Capacitive touch button plug-and-play launcher for TrainerBot.")
    parser.add_argument("--pin", type=int, default=17, help="BCM GPIO pin wired to touch OUT (default: 17 = Pin 11).")
    parser.add_argument("--hold-stop-sec", type=float, default=3.0, help="Hold duration to stop system (default: 3.0s).")
    parser.add_argument("--entrance", action="store_true", help="Play victory_song.py before launching.")
    parser.add_argument("--device", default="auto", help="ALSA device for chime / entrance audio.")
    parser.add_argument("launch_args", nargs=argparse.REMAINDER, help="Extra ROS args passed to start_bot_auto.sh.")
    args = parser.parse_args()

    alsa_dev = _resolve_alsa_device(args.device)
    reader = TouchButtonReader(args.pin)
    print(f"[touch_launcher] Listening on GPIO{args.pin} via {reader.backend_name} (hold {args.hold_stop_sec:.1f}s to stop).")
    _play_chime([(523.25, 0.08), (659.25, 0.08), (783.99, 0.14)], alsa_dev)

    stop_requested = False

    def _on_signal(_sig, _frame):
        nonlocal stop_requested
        stop_requested = True

    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)

    bot_proc: subprocess.Popen | None = None
    press_start: float | None = None
    cooldown_until = 0.0
    action_taken_during_hold = False
    booting_until = 0.0
    next_pulse_at = 0.0

    start_script = os.path.join(SCRIPT_DIR, "start_bot_auto.sh")
    stop_script = os.path.join(SCRIPT_DIR, "stop_system.sh")
    victory_script = os.path.join(SCRIPT_DIR, "victory_song.py")

    def _is_running() -> bool:
        return bot_proc is not None and bot_proc.poll() is None

    def _start_bot(play_entrance: bool) -> None:
        nonlocal bot_proc, cooldown_until, booting_until, next_pulse_at
        _play_chime([(587.33, 0.09), (880.00, 0.16)], alsa_dev)
        cmd = ["bash", start_script, *args.launch_args]
        with open(LOG_PATH, "w", encoding="utf-8") as log_fh:
            bot_proc = subprocess.Popen(
                cmd,
                cwd=REPO_DIR,
                stdout=log_fh,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        if play_entrance and os.path.isfile(victory_script):
            subprocess.run(
                [sys.executable, victory_script, "--synth", "--device", alsa_dev, "--duration", "12"],
                timeout=20,
            )
            booting_until = 0.0
        else:
            now_t = time.monotonic()
            booting_until = now_t + 28.0
            next_pulse_at = now_t + 1.2
        print(f"[touch_launcher] Started PID {bot_proc.pid} (log: {LOG_PATH}). Hold {args.hold_stop_sec:.1f}s to stop.")
        cooldown_until = time.monotonic() + 1.5

    try:
        while not stop_requested:
            now = time.monotonic()
            if bot_proc is not None and bot_proc.poll() is not None:
                print(f"[touch_launcher] TrainerBot exited with code {bot_proc.returncode}.")
                bot_proc = None
                booting_until = 0.0

            if booting_until > 0.0 and _is_running():
                if _ports_ready() or now >= booting_until:
                    booting_until = 0.0
                elif now >= next_pulse_at:
                    _play_chime([(440.0, 0.07), (554.37, 0.09)], alsa_dev)
                    next_pulse_at = now + 2.4

            pressed = reader.is_pressed()
            if now < cooldown_until:
                time.sleep(0.05)
                continue

            if pressed:
                if press_start is None:
                    press_start = now
                    action_taken_during_hold = False

                held_sec = now - press_start
                if not action_taken_during_hold and held_sec >= args.hold_stop_sec:
                    if _is_running():
                        print("[touch_launcher] Long touch detected -> stopping TrainerBot & LiDAR...")
                        _play_chime([(523.25, 0.10), (349.23, 0.20)], alsa_dev)
                        subprocess.run(["bash", stop_script], timeout=15)
                        bot_proc = None
                        action_taken_during_hold = True
                        cooldown_until = time.monotonic() + 1.0
                    else:
                        print("[touch_launcher] Easter egg 3s hold -> Final Countdown entrance + launch!")
                        _start_bot(play_entrance=True)
                        action_taken_during_hold = True
            else:
                if press_start is not None:
                    held_sec = now - press_start
                    press_start = None
                    if not action_taken_during_hold and not _is_running() and held_sec >= 0.05:
                        print("[touch_launcher] Touch detected -> launching TrainerBot!")
                        _start_bot(play_entrance=bool(args.entrance))
                    elif _is_running() and not action_taken_during_hold and held_sec >= 0.05:
                        print(f"[touch_launcher] Already running (held {held_sec:.1f}s; hold >= {args.hold_stop_sec:.1f}s to stop).")
                        cooldown_until = time.monotonic() + 0.3

            time.sleep(0.05)
    finally:
        reader.close()

    return 0


if __name__ == "__main__":
    sys.exit(main())
