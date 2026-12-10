#!/usr/bin/env python3
"""Standalone entrance / victory music player for TrainerBot's MAX98357A speaker.

Zero ROS dependencies — runs completely standalone.
Default behavior (no arguments):
  Plays the built-in synthesized "Final Countdown" synth-brass entrance riff
  (works offline forever, no files or internet needed).

Optional explicit modes:
  python3 scripts/victory_song.py --local
  python3 scripts/victory_song.py ~/Music/final_countdown.mp3
  python3 scripts/victory_song.py --search "Europe The Final Countdown" --duration 20
  python3 scripts/victory_song.py --search "Europe The Final Countdown" --save ~/Music/final_countdown.mp3
"""

import argparse
import math
import os
import re
import shutil
import socket
import struct
import subprocess
import sys

SAMPLE_RATE = 24000

NOTE_HZ = {
    "REST": 0.0,
    # Driving 80s synth bass register (audible harmonics through small speakers)
    "B1": 61.74,
    "C#2": 69.30,
    "D2": 73.42,
    "E2": 82.41,
    "F#2": 92.50,
    "A2": 110.00,
    "B2": 123.47,
    "C#3": 138.59,
    "D3": 146.83,
    "E3": 164.81,
    "F#3": 185.00,
    # Lead synth brass register
    "F#4": 369.99,
    "G#4": 415.30,
    "A4": 440.00,
    "B4": 493.88,
    "C#5": 554.37,
    "D5": 587.33,
    "E5": 659.25,
    "F#5": 739.99,
}

# Classic 80s synth-brass + driving bass groove (~118 BPM):
# (lead_note, bass_note, duration_s, boom_hit)
# Each phrase ends its pickup ("pa-ra-ra-raaa") then drops a standalone solo "BOOOM!" hit.
FINAL_COUNTDOWN_RIFF = [
    # Phrase 1: pa-ra-ra-raaa -> BOOOM!
    ("C#5", "F#2", 0.12, False), ("B4", "F#2", 0.12, False),
    ("C#5", "F#2", 0.42, False), ("F#4", "F#2", 0.44, False),
    ("REST", "D2", 0.44, True),
    # Phrase 2: pa-ra-ra-pa-pa -> BOOOM!
    ("D5", "D2", 0.12, False), ("C#5", "D2", 0.12, False),
    ("D5", "D2", 0.22, False), ("C#5", "D2", 0.22, False),
    ("B4", "B1", 0.46, False),
    ("REST", "B1", 0.42, True),
    # Phrase 3: pa-ra-ra-raaa -> BOOOM!
    ("D5", "B1", 0.12, False), ("C#5", "B1", 0.12, False),
    ("D5", "B1", 0.42, False), ("F#4", "B1", 0.44, False),
    ("REST", "E2", 0.44, True),
    # Turnaround: pa-ra-ra-pa-pa-ra-raaa -> BOOOM!
    ("B4", "E2", 0.12, False), ("A4", "E2", 0.12, False),
    ("B4", "E2", 0.22, False), ("A4", "E2", 0.22, False),
    ("G#4", "E2", 0.22, False), ("B4", "C#2", 0.22, False), ("A4", "C#2", 0.50, False),
    ("REST", "F#2", 0.44, True),
    # Finale repeat -> big ending BOOOM!
    ("C#5", "F#2", 0.12, False), ("B4", "F#2", 0.12, False),
    ("C#5", "F#2", 0.42, False), ("F#4", "F#2", 0.44, False),
    ("REST", "D2", 0.42, True),
    ("D5", "D2", 0.12, False), ("C#5", "D2", 0.12, False),
    ("D5", "D2", 0.22, False), ("C#5", "D2", 0.22, False),
    ("B4", "F#2", 0.46, False),
    ("REST", "F#2", 0.62, True),
]


def resolve_alsa_device(requested: str = "auto") -> str:
    """Resolve 'auto' to the Pi I2S playback card via `aplay -l`."""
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
            if any(
                k in lower
                for k in (
                    "googlevoicehat",
                    "voicehat",
                    "sndrpigooglevoi",
                    "max98357",
                    "hifiberry",
                    "i2s",
                )
            ):
                return f"plughw:{card_num},0"
    except Exception:
        pass
    return "default"


def _has_internet(timeout_s: float = 2.0) -> bool:
    try:
        sock = socket.create_connection(("www.youtube.com", 443), timeout=timeout_s)
        sock.close()
        return True
    except OSError:
        return False


def _play_raw_pcm(pcm_bytes: bytes, alsa_device: str, sample_rate: int = SAMPLE_RATE) -> int:
    if os.environ.get("PULSE_SERVER") and shutil.which("paplay"):
        cmd = [
            "paplay", "--raw",
            f"--rate={sample_rate}", "--format=s16le", "--channels=1",
        ]
    elif shutil.which("aplay"):
        cmd = [
            "aplay", "-q", "-D", alsa_device,
            "-f", "S16_LE", "-r", str(sample_rate), "-c", "1", "-t", "raw",
        ]
    else:
        print("[ERROR] Neither `aplay` nor `paplay` found on PATH.", file=sys.stderr)
        return 1

    proc = subprocess.run(cmd, input=pcm_bytes)
    return proc.returncode


def _synthesize_final_countdown(
    volume: float = 0.65,
    duration_limit: float | None = None,
    sample_rate: int = SAMPLE_RATE,
) -> bytes:
    """Synthesize polyphonic 80s synth-brass + driving bass & boom kick (16-bit mono PCM)."""
    vol = max(0.05, min(1.0, float(volume)))
    frames = bytearray()
    elapsed = 0.0
    bass_phase_t = 0.0

    for lead_name, bass_name, dur_s, boom_hit in FINAL_COUNTDOWN_RIFF:
        if duration_limit is not None and elapsed >= duration_limit:
            break
        if duration_limit is not None and elapsed + dur_s > duration_limit:
            dur_s = max(0.05, duration_limit - elapsed)
        elapsed += dur_s

        lead_freq = NOTE_HZ[lead_name]
        bass_freq = NOTE_HZ[bass_name]
        total = max(1, int(sample_rate * dur_s))
        attack = max(1, int(sample_rate * 0.016))
        release = max(1, int(sample_rate * 0.045))
        is_solo_boom = boom_hit and lead_freq <= 0.0
        kick_samples = int(sample_rate * (0.145 if is_solo_boom else 0.095))

        for i in range(total):
            t = i / sample_rate
            total_t = bass_phase_t + t

            lead_sig = 0.0
            if lead_freq > 0.0:
                lead_env = 1.0
                if i < attack:
                    lead_env = i / attack
                elif i > total - release:
                    lead_env = max(0.0, (total - i) / release)
                w1 = 2.0 * math.pi * lead_freq * t
                w2 = 2.0 * math.pi * (lead_freq * 1.004) * t
                brass = (
                    0.50 * math.sin(w1)
                    + 0.22 * math.sin(2.0 * w1)
                    + 0.12 * math.sin(3.0 * w1)
                    + 0.05 * math.sin(5.0 * w1)
                    + 0.30 * math.sin(w2)
                )
                lead_sig = brass * lead_env * 0.62

            bass_sig = 0.0
            if bass_freq > 0.0:
                # Emphasize 2nd/3rd harmonics alongside fundamental so small 4-ohm speakers punch cleanly
                wb = 2.0 * math.pi * bass_freq * total_t
                bass_env = min(1.0, i / max(1, int(sample_rate * 0.012)))
                if is_solo_boom:
                    bass_env *= max(0.30, 1.0 - 0.55 * (i / total))
                elif not boom_hit and i > total - release:
                    bass_env *= max(0.35, (total - i) / release)
                bass_gain = 0.78 if is_solo_boom else 0.42
                bass_sig = (
                    0.48 * math.sin(wb)
                    + 0.62 * math.sin(2.0 * wb)
                    + 0.30 * math.sin(3.0 * wb)
                    + 0.12 * math.sin(4.0 * wb)
                ) * bass_env * bass_gain

            kick_sig = 0.0
            if boom_hit and i < kick_samples:
                k_frac = i / kick_samples
                kick_hz = (185.0 - 123.0 * (k_frac ** 0.50)) if is_solo_boom else (165.0 - 97.0 * (k_frac ** 0.55))
                kick_env = math.exp((-3.8 if is_solo_boom else -5.0) * k_frac)
                kick_gain = 0.92 if is_solo_boom else 0.60
                kick_sig = kick_gain * kick_env * math.sin(2.0 * math.pi * kick_hz * t)

            mixed = math.tanh((lead_sig + bass_sig + kick_sig) * 1.15)
            sample = int(max(-32767, min(32767, mixed * vol * 21500)))
            frames.extend(struct.pack("<h", sample))

        bass_phase_t += dur_s

    return bytes(frames)


def _play_audio_source(
    src: str, alsa_device: str, volume: float, duration_limit: float | None
) -> int:
    vol = max(0.05, min(1.0, float(volume)))
    has_ffmpeg = shutil.which("ffmpeg") is not None
    use_pulse = bool(os.environ.get("PULSE_SERVER")) and shutil.which("paplay") is not None

    if has_ffmpeg and (use_pulse or shutil.which("aplay") is not None):
        ff_cmd = ["ffmpeg", "-loglevel", "warning", "-i", src]
        if duration_limit is not None and duration_limit > 0:
            ff_cmd.extend(["-t", str(duration_limit)])
        ff_cmd.extend([
            "-filter:a", f"volume={vol:.2f}",
            "-f", "s16le", "-ar", str(SAMPLE_RATE), "-ac", "1", "-",
        ])
        play_cmd = (
            ["paplay", "--raw", f"--rate={SAMPLE_RATE}", "--format=s16le", "--channels=1"]
            if use_pulse
            else ["aplay", "-q", "-D", alsa_device, "-f", "S16_LE", "-r", str(SAMPLE_RATE), "-c", "1", "-t", "raw"]
        )
        ff = subprocess.Popen(ff_cmd, stdout=subprocess.PIPE)
        ap = subprocess.Popen(play_cmd, stdin=ff.stdout)
        if ff.stdout:
            ff.stdout.close()
        ap.wait()
        ff.wait()
        return ap.returncode

    if os.path.exists(src) and shutil.which("mpg123"):
        cmd = (
            ["mpg123", "-q", "-a", alsa_device, src]
            if (not use_pulse and alsa_device != "default")
            else ["mpg123", "-q", src]
        )
        return subprocess.run(cmd).returncode

    print("[ERROR] Install `ffmpeg` (and `aplay`) to stream or play audio files.", file=sys.stderr)
    return 1


def _resolve_ytdlp_stream_url(target: str) -> str | None:
    if not shutil.which("yt-dlp"):
        return None
    res = subprocess.run(
        ["yt-dlp", "-f", "bestaudio/best", "--no-playlist", "-g", target],
        capture_output=True, text=True, timeout=20,
    )
    if res.returncode != 0:
        return None
    lines = [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]
    return lines[0] if lines else None


def _save_mp3_with_ytdlp(target: str, output_path: str) -> bool:
    if not shutil.which("yt-dlp"):
        print("[WARN] `yt-dlp` not installed; cannot save offline MP3.", file=sys.stderr)
        return False
    out_abs = os.path.abspath(os.path.expanduser(output_path))
    os.makedirs(os.path.dirname(out_abs), exist_ok=True)
    stem, ext = os.path.splitext(out_abs)
    template = f"{stem}.%(ext)s" if ext.lower() == ".mp3" else f"{out_abs}.%(ext)s"
    res = subprocess.run(
        [
            "yt-dlp", "-x", "--audio-format", "mp3",
            "--no-playlist", "-o", template, target,
        ],
        timeout=180,
    )
    return res.returncode == 0


def _find_default_local_mp3() -> str | None:
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.path.expanduser("~/Music/final_countdown.mp3"),
        os.path.expanduser("~/Music/victory.mp3"),
        os.path.join(here, "audio", "final_countdown.mp3"),
        os.path.join(here, "audio", "victory.mp3"),
    ]
    for path in candidates:
        if os.path.isfile(path) and os.path.getsize(path) > 0:
            return path
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Standalone TrainerBot victory / entrance music player.")
    parser.add_argument("source", nargs="?", help="Local audio file path OR http(s):// URL (YouTube / MP3).")
    parser.add_argument("--search", help="YouTube search query to stream or save (requires yt-dlp + internet).")
    parser.add_argument("--save", help="Download audio as MP3 to this path (e.g. ~/Music/final_countdown.mp3).")
    parser.add_argument("--device", default="auto", help="ALSA device (default: auto-detect I2S MAX98357A).")
    parser.add_argument("--volume", type=float, default=0.65, help="Output scale 0.05..1.0 (default: 0.65).")
    parser.add_argument("--duration", type=float, default=None, help="Optional clip limit in seconds.")
    parser.add_argument("--synth", action="store_true", help="Play built-in Final Countdown synth brass intro (default when no source/search/local given).")
    parser.add_argument("--local", action="store_true", help="Look for cached ~/Music/final_countdown.mp3 or victory.mp3 instead of synth.")
    args = parser.parse_args()

    alsa_dev = resolve_alsa_device(args.device)
    print(f"[victory_song] Audio device: {alsa_dev}")

    if args.synth or (not args.source and not args.search and not args.save and not args.local):
        print("[victory_song] Playing built-in Final Countdown synth intro!")
        pcm = _synthesize_final_countdown(volume=args.volume, duration_limit=args.duration)
        return _play_raw_pcm(pcm, alsa_dev)

    # Save mode (for pre-caching offline entrance music at home)
    if args.save:
        target = f"ytsearch1:{args.search}" if args.search else args.source
        if not target:
            print("[ERROR] Pass a URL or --search query with --save.", file=sys.stderr)
            return 2
        if not _has_internet():
            print("[ERROR] Internet is required to download with --save.", file=sys.stderr)
            return 1
        print(f"[victory_song] Downloading MP3 to {os.path.expanduser(args.save)}...")
        if _save_mp3_with_ytdlp(target, args.save):
            saved = os.path.expanduser(args.save)
            if os.path.isfile(saved):
                return _play_audio_source(saved, alsa_dev, args.volume, args.duration)
            return 0
        return 1

    # Search or URL mode
    if args.search or (args.source and re.match(r"^https?://", args.source, re.IGNORECASE)):
        target = f"ytsearch1:{args.search}" if args.search else args.source
        if _has_internet():
            stream_url = _resolve_ytdlp_stream_url(target)
            if stream_url:
                print("[victory_song] Streaming audio via yt-dlp...")
                if _play_audio_source(stream_url, alsa_dev, args.volume, args.duration) == 0:
                    return 0
            elif args.source and not args.search:
                print("[victory_song] Streaming direct audio URL...")
                if _play_audio_source(args.source, alsa_dev, args.volume, args.duration) == 0:
                    return 0
        else:
            print("[victory_song] No internet detected — falling back to offline audio.")

    # Local file explicit or --local opt-in
    local_path = None
    if args.source and os.path.isfile(os.path.expanduser(args.source)):
        local_path = os.path.expanduser(args.source)
    elif args.local:
        local_path = _find_default_local_mp3()
    if local_path:
        print(f"[victory_song] Playing local file: {local_path}")
        return _play_audio_source(local_path, alsa_dev, args.volume, args.duration)

    # Ultimate offline fallback: zero-dependency synth Final Countdown
    print("[victory_song] Playing offline Final Countdown synth intro!")
    pcm = _synthesize_final_countdown(volume=args.volume, duration_limit=args.duration)
    return _play_raw_pcm(pcm, alsa_dev)


if __name__ == "__main__":
    sys.exit(main())
