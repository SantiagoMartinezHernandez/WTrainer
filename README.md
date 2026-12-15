# TurtleTrainer (TrainerBot) — All-on-Pi Rehabilitation & Auto-Framing Robot

**ProFab / LearningLab HS 2026** — Developed by **Andres Santiago Martínez Hernández** & **Assaf Cohen**

TurtleTrainer turns a TurtleBot3 Burger into a **fully standalone physical-therapy camera assistant** running natively on a Raspberry Pi 4 (4 GB RAM, ~1.3 GB used) with **zero external laptop compute required**. One shared USB camera + MediaPipe Pose stream drives both **Assaf's exercise counter, gauge, and PDF/JSON clinical reports** (`Page 1`) and **Santiago's custom 3D-mounted tilt camera, 20 Hz PID/LiDAR auto-framing, I2S audio/mic hardware, capacitive touch launcher, and hybrid Gemini Live / offline Vosk voice coaching** (`Page 1` & `Page 2`). Any phone, iPad, or laptop on the same Wi-Fi opens the unified dashboard at `http://tbot.local:1880/dashboard/page1`.

- **Live Interactive Web Showcase (GitHub Pages):** **[santiagomartinezhernandez.github.io/WTrainer](https://santiagomartinezhernandez.github.io/WTrainer/)**
- **Live 10-Feature Demo Video:** **[Watch Streaming Player (`demo.html`)](https://santiagomartinezhernandez.github.io/WTrainer/demo.html)** · [Download 1080p HD (`TurtleTrainerPolished.mp4`)](https://github.com/SantiagoMartinezHernandez/WTrainer/raw/main/documents/TurtleTrainerPolished.mp4)
- **Interactive ROS 2 Nodes & Topics Viewer:** [Open Live Interactive HTML (`ros_architecture.html`)](https://santiagomartinezhernandez.github.io/WTrainer/ros_architecture.html) · [Source File](docs/ros_architecture.html)
- **Final Presentation Deck:** [TrainerBot-ProFab-Assaf-and-Santiago.pptx](documents/TrainerBot-ProFab-Assaf-and-Santiago.pptx)
- **Hardware Wiring & Pinout Guide:** [docs/WIRING_AND_SETUP.md](docs/WIRING_AND_SETUP.md)
- **System & Exercise Architecture:** [ARCHITECTURE.md](ARCHITECTURE.md) · [exercise_app/README.md](exercise_app/README.md)

---

## Project Showcase (Front & Center)

### 1. Interactive ROS 2 Architecture Visualization (All-on-Pi)
> GitHub strips interactive JavaScript inside Markdown READMEs for security — **click the diagram or buttons below to launch the live interactive web viewer on GitHub Pages** (filter by subsystem, hover topic lines, and click any node for exact ROS 2 publishers/subscribers and hardware bindings):

[![Interactive ROS 2 Architecture — Click to Open Live Viewer](docs/ros_architecture_preview.svg)](https://santiagomartinezhernandez.github.io/WTrainer/ros_architecture.html)

**[Launch Full Interactive Showcase (Video + ROS 2 Map)](https://santiagomartinezhernandez.github.io/WTrainer/)** · **[Open Interactive ROS 2 Map (`ros_architecture.html`)](https://santiagomartinezhernandez.github.io/WTrainer/ros_architecture.html)** · **[Static SVG](docs/ros_architecture_preview.svg)**

### 2. Live 10-Feature Demo Video
[![Watch TurtleTrainer 10-Feature Demo](documents/demo_poster.png)](https://santiagomartinezhernandez.github.io/WTrainer/demo.html)

> **[Play Video Now (Instant GitHub Pages Stream + 10 Chapter Jumps)](https://santiagomartinezhernandez.github.io/WTrainer/demo.html)** · **[Play on Full Showcase](https://santiagomartinezhernandez.github.io/WTrainer/#demo-video)** · **[Download Full 1080p HD (`TurtleTrainerPolished.mp4`)](https://github.com/SantiagoMartinezHernandez/WTrainer/raw/main/documents/TurtleTrainerPolished.mp4)**

### 3. Custom 3D-Printed Housings & Assembled Robot
![TurtleTrainer Assembled 3D Housings Visual Approximation](documents/turtletrainer_assembled_preview.jpg)

*Visual studio approximation of the assembled TurtleBot3 Burger wearing all five matte-black 3D-printed housings (`SupportCam_v2`, `camPole_v2`, `TouchPod_TTP223`, `MicPod_INMP441`, and `SpeakerPod_3W4Ohm`).*

- **Ready-to-Print STL Files ([documents/3d_prints/](documents/3d_prints/)):**
  - [SupportCam_v2.stl](documents/3d_prints/SupportCam_v2.stl) — Top/bottom Lego-tolerance snap bracket + open bottom HS-81 wire window + filleted camera forks
  - [camPole_v2.stl](documents/3d_prints/camPole_v2.stl) — Servo-horn snap-fit arm & webcam mounting pole
  - [TouchPod_TTP223.stl](documents/3d_prints/TouchPod_TTP223.stl) — Top-plate snap-fit housing for the TTP223 capacitive launcher button
  - [MicPod_INMP441.stl](documents/3d_prints/MicPod_INMP441.stl) — Acoustic drum clip housing for the INMP441 I2S microphone
  - [SpeakerPod_3W4Ohm.stl](documents/3d_prints/SpeakerPod_3W4Ohm.stl) — Rear/side slotted grille cradle for the 3W 4 Ω speaker

---

## 10 Verified System Features (`TurtleTrainerPolished.mp4`)

| # | Video Cue | Feature | Implementation Highlights |
| :-: | :-: | --- | --- |
| 1 | `0:12` | **All-in-Robot Plug & Play** | Tap the TTP223 capacitive sensor (`touch_launcher.py`) → boot chime plays, ROS 2 + Node-RED start natively on Pi, iPad opens `http://tbot.local:1880/dashboard/page1`. |
| 2 | `0:34` | **Remote Drive & Tilt Control** | Responsive iPad/browser **Forward / Reverse / Left / Right / Stop** chassis buttons + **Camera Up / Camera Down** tilt commands for effortless setup. |
| 3 | `0:48` | **20 Hz PID & LiDAR Auto-Framing** | Tracks both shoulders (`mid_x`, `mid_y`, width), turns wheels via PID yaw, tilts the camera smoothly on GPIO 12 HW PWM, and uses foreground-cluster LiDAR to both advance and retreat (`1.40 m` target). |
| 4 | `1:08` | **UI / Voice Redundancy & Offline Fallback** | Speech commands and Node-RED buttons drive the same `/trainerbot/selected_game` → `/trainerbot/active_exercise` bus. On launch, `start_bot_auto.sh` probes internet for `2.5 s` and selects Gemini Live online or offline Vosk STT + cached UK/`espeak-ng` TTS. |
| 5 | `1:23` | **On-Pi Computer Vision Routines** | MediaPipe Pose runs natively on Pi (`exercise_node.py` + `vision_pose_node.py`) for **Pull-ups**, **Dips**, **Seated Forward Lean**, and catalog guided routines (`exercise_catalog.json`), plus adaptive UVC + gamma/CLAHE lighting (`auto_luminosity.py`). |
| 6 | `1:30` | **Biomechanical Hallmarks & Honest AI Coaching** | Reuses MediaPipe's 33 landmarks on `/trainerbot/anonymized_landmarks` to compute objective `detected_form_issues` (shoulder/torso tilt, spine lean, elbow asymmetry, head offset). Gemini Live flags real bad form (e.g., `16.5°` tilt) rather than giving false praise, without sharing raw private video by default. |
| 7 | `1:47` | **Wake-Word & Echo Suppression** | Requires `"Hey turtle"` after `3 s` of conversational silence (ignoring stray room chatter), while half-duplex gating (`speaker_busy` + `0.85 s` holdoff + `0.90 s` ALSA PCM drain) prevents self-interruption and clipped speech. |
| 8 | `2:05` | **Visual Angle Gauge & Rep Counting** | Whole-degree live arc gauge, MediaPipe overlay, and deterministic `ExerciseSet` completion state machine (`150° → ≤90° → 150°` arms; `≥85° → ≤65° → ≥85°` seated forward lean). |
| 9 | `2:14` | **Safety-First Stop & Watchdogs** | Dual-path emergency/set stop (`"Hey turtle, stop training"` or **End session**), LiDAR `0.90 m` front / `0.40 m` rear safety guardrails, `0.25 m` manual floor check, and `1.8 s` loss-of-target timeout. |
| 10 | `2:31–3:36` | **PDF/JSON Reports & Clean Power-Off** | Instant JSON + PDF generation (`exercise_report.js`) downloadable directly from any browser (`View PDF` / `All Reports` via `reports_http_middleware.js`), plus `3 s` capacitive touch hold → chime + `stop_system.sh` cleanly stopping ROS nodes and LiDAR motor. |

---

## All-on-Pi Standalone Architecture

All perception, control, speech, and UI processes run concurrently inside **~1.3 GB RAM** on the Pi 4 (leaving ~2.4 GB headroom):

```mermaid
flowchart TD
    TOUCH["TTP223 Touch Button (GPIO 17)"] -->|Tap: boot / 3s hold: stop| BOOT["start_bot_auto.sh · 2.5s Wi-Fi probe"]
    BOOT -->|Online + API key / Offline| COACH_AI["gemini_live_node.py (Gemini Live or Vosk STT)"]
    CAM["USB Camera + AutoLuminosity"] -->|/image_raw/compressed| EX["exercise_node.py (Assaf's CV + ExerciseSet)"]
    CAM -->|/image_raw/compressed| VIS["vision_pose_node.py (Idle & Guided CV)"]
    EX & VIS -->|/trainerbot/target_observation| PID["robot_pid_controller_node.py (20 Hz PID + LiDAR)"]
    EX & VIS -->|/trainerbot/anonymized_landmarks| COACH_AI
    MIC["INMP441 I2S Mic (GPIO 18/19/20)"] -->|speaker_busy + 0.85s holdoff| COACH_AI
    COACH_AI -->|/trainerbot/tts_text & /audio_out| SPK["MAX98357A I2S Amp (GPIO 18/19/21)"]
    PID -->|/cmd_vel| BASE["TurtleBot3 OpenCR + LDS-03 LiDAR"]
    PID -->|/trainerbot/camera_tilt| SERVO["servo_node.py (GPIO 12 50Hz HW PWM)"]
    EX -->|/trainerbot/exercises/preview & session| BRIDGE["rosbridge_websocket (:9090)"]
    BRIDGE <-->|WebSocket| NR["Node-RED (:1880) + exercise_report.js + HTTP PDFs"]
    NR <-->|HTTP over Wi-Fi| UI["Phone / iPad / Laptop Browser (tbot.local:1880)"]
```

### Key ROS 2 Topic Map

| Topic | Type / Direction | Purpose |
| --- | --- | --- |
| `/image_raw/compressed` | `CompressedImage` (`usb_cam` → `exercise_node`, `vision_pose_node`) | Shared live JPEG camera stream (`640x480` MJPG + UVC auto-exposure/focus/WB). |
| `/trainerbot/selected_game` | `String` (`Node-RED` → `rehab_coach_node`) | UI selection & action triggers (`pull_up`, `dip`, `core_reach`, `start_follower`, `stop_follower`, `suggest_routine`, `more_details`, `stop`). |
| `/trainerbot/voice_command` | `String` (`gemini_live_node` → `rehab_coach_node`) | Parsed voice commands mirroring every dashboard button. |
| `/trainerbot/active_exercise` | `String` JSON (`rehab_coach_node` → vision & PID nodes) | Authoritative active exercise + unique `selection_id` + stationary mode flag. |
| `/trainerbot/target_observation` | `String` JSON (`exercise_node` / `vision_pose_node` → `robot_pid_controller_node`) | Normalized shoulder midpoint `(mid_x, mid_y)` and width gated by `selection_id`. |
| `/trainerbot/anonymized_landmarks` | `String` JSON (`exercise_node` / `vision_pose_node` → `gemini_live_node`) | Privacy-preserving posture telemetry (elbow/hip angles, shoulder/torso tilt, elbow asymmetry, head offset). |
| `/trainerbot/camera_tilt` | `Float32` (`robot_pid_controller_node` / UI → `servo_node`) | Smooth trapezoidal tilt setpoint for the GPIO 12 hardware PWM servo (`-45°` to `+45°`). |
| `/trainerbot/follow_enable` / `follow_active` | `Bool` | Bidirectional auto-framing state sync between coach, UI, and PID controller. |
| `/trainerbot/base_drive` | `String` / `Twist` | Manual iPad drive commands with watchdog release stop and LiDAR safety clamping. |
| `/trainerbot/exercises/preview` | `String` JSON (`exercise_node` → Node-RED Page 1) | Annotated pose image + live joint angle. |
| `/trainerbot/exercises/session` | `String` JSON (`exercise_node` → Node-RED Page 1) | Rep count, timestamps, and `finished` state trigger for `exercise_report.js` PDF + JSON export. |
| `/trainerbot/mic_active` / `speaker_busy` | `Bool` | Voice activation toggle + hardware half-duplex echo suppression lock. |
| `/trainerbot/user_transcript` / `coach_message` | `String` | Live STT transcription and coach feedback mirrored on both dashboard pages and TTS. |

---

## Hardware Fabrication & Wiring Summary

Full pinout table and ASCII schematic: **[docs/WIRING_AND_SETUP.md](docs/WIRING_AND_SETUP.md)**.

- **Mobile Base & Sensors:** TurtleBot3 Burger, OpenCR motor board, **LDS-03 LiDAR** (`/scan`), and **Raspberry Pi 4 (4 GB RAM)** running ROS 2 Jazzy.
- **Custom 3D-Printed Camera Housing & Tilt Mount:** Houses the USB webcam, HS-81 servo horn, and peripherals cleanly on top of the Burger waffle deck using our Lego-tolerance snap-fit CAD suite ([documents/3d_prints/](documents/3d_prints/)). Driven via **50 Hz Linux sysfs hardware PWM0 (`GPIO 12`, Pin 32)** via [scripts/enable_hw_pwm.sh](scripts/enable_hw_pwm.sh) for zero-jitter tilt.
- **I2S Digital Audio Pair:** **MAX98357A Class-D Amplifier** + 4 Ω speaker (`GPIO 18` BCLK, `GPIO 19` LRC, `GPIO 21` DIN) and **INMP441 I2S MEMS Microphone** (`3.3 V`, `GPIO 18` SCK, `GPIO 19` WS, `GPIO 20` SD).
- **Capacitive Touch Launcher:** 3-pin **TTP223 touch sensor** powered at **3.3 V** (`Pin 17` VDD, `Pin 25` GND, `GPIO 17` / `Pin 11` OUT) for laptop-free boot and shutdown.
- **5V 3×3 Breakout Bus:** Improvised power distribution rail splitting Pi Pins `2`/`4` (`5V`) + `GND` safely across the OpenCR connection, tilt servo `VCC`, and `MAX98357A` `VIN`.

---

## Quick Start — Plug-and-Play All-on-Pi Mode (Recommended)

### 1. One-Time Setup on the Raspberry Pi

```bash
cd ~/turtlebot3_ws
colcon build --packages-select trainerbot_rehab
source install/setup.bash

cd ~/turtlebot3_ws/src/trainerbot_rehab

# 1) Enable zero-jitter Linux hardware PWM on GPIO 12 (reboot if prompted)
bash scripts/enable_hw_pwm.sh

# 2) Pre-cache offline Google UK TTS voices + local Vosk STT model (while on Wi-Fi)
python3 scripts/precache_uk_voice.py --with-vosk

# 3) Optional: add GEMINI_API_KEY for online Gemini Live coaching
cp .env.example .env   # then edit .env with your key

# 4) Install local Node-RED dashboard dependencies once
bash scripts/start_dashboard_native.sh --install-only

# 5) Install auto-boot systemd capacitive touch launcher
bash scripts/install_touch_service.sh
```

> Pass `--entrance` to `install_touch_service.sh` if you want every tap to play the synthesized *"Final Countdown"* intro; otherwise a **short tap** plays a clean chime and boots `start_bot_auto.sh`, while a **3-second hold while idle** triggers the synth Easter egg and **3-second hold while running** cleanly shuts down ROS nodes + LiDAR (`stop_system.sh`).

### 2. Daily Plug-and-Play Operation

1. Power on the TurtleBot3 and wait ~20–30 s for the Pi boot ready chime.
2. **Tap the TTP223 touch sensor** (or run `bash scripts/start_bot_auto.sh` over SSH).
3. `start_bot_auto.sh` automatically checks `generativelanguage.googleapis.com` (2.5 s timeout):
   - **Home / Wi-Fi with internet + `.env` key:** Gemini Live + Google UK TTS enabled (`ONLINE`).
   - **ProFab / offline lab Wi-Fi:** automatically switches to local **Vosk STT** + cached UK/`espeak-ng` TTS (`OFFLINE`).
4. Open **`http://tbot.local:1880/dashboard/page1`** (Assaf's Page 1) or **`http://tbot.local:1880/dashboard/santi`** (Santi's Page 2) on any phone, iPad, or laptop browser on the same Wi-Fi.
5. **Victory / Entrance Riff standalone test:** `python3 scripts/victory_song.py` (plays the synthesized 80s brass + bass `"BOOOM!"` riff offline via `MAX98357A`).
6. **Clean Shutdown:** Drive the bot back and **hold the capacitive touch button for 3 seconds** until the chime plays (or run `bash scripts/stop_system.sh`) so both ROS 2 nodes and the spinning LiDAR motor stop safely.

---

## Alternative Mode — Assaf's Lab Docker & SSH Tunnel Setup

If you prefer Assaf's original ProFab lab architecture (Node-RED + report writer running inside Docker on the laptop over an SSH tunnel on ports `1882` / `29091`), follow the exact steps below:

### 1. Build the laptop dashboard

On the **laptop**, use university Wi-Fi for this step. In PowerShell run `wsl -d Ubuntu-24.04` to open Ubuntu:

```bash
cd /mnt/c/dev/profab_project
sudo docker build -f exercise_app/interface/Dockerfile -t trainerbot-ui:17 .
```

### 2. Connect to the robot on ProFab

Boot the robot on **ProFab**, run `hostname -I` on the Pi (usually `192.168.1.108`), switch Windows Wi-Fi to **ProFab**, and verify SSH:

```bash
read -rp "Robot IP on ProFab: " ROBOT
ssh -F tbot.ssh.conf "$ROBOT" hostname
```

### 3. Build the lab archive on the Pi (if deploying from tarball)

```bash
scp -F tbot.ssh.conf .tmp/trainerbot-lab17.tar.gz "$ROBOT:~/"
```

On the **Pi**:

```bash
source /opt/ros/jazzy/setup.bash
source ~/turtlebot3_ws/install/setup.bash
mkdir -p ~/trainerbot-assaf-lab/src/trainerbot_rehab
cd ~/trainerbot-assaf-lab || exit
tar -xzf ~/trainerbot-lab17.tar.gz -C src/trainerbot_rehab &&
colcon build --packages-select trainerbot_rehab
source install/local_setup.bash
export POSE_LANDMARKER_MODEL_PATH="$HOME/trainerbot-assaf-lab/src/trainerbot_rehab/models/pose_landmarker_lite.task"
export TRAINERBOT_VISION_PYTHON=/usr/bin/python3
```

### 4. Start the 3-terminal Docker demo

1. **Pi terminal (ROS stack, offline mode):**

   ```bash
   export ROS_DOMAIN_ID=108
   export TRAINERBOT_ENABLE_GEMINI=0 TRAINERBOT_ENABLE_ONLINE_TTS=0
   ros2 launch trainerbot_rehab all_on_bot.launch.py start_following:=false
   ```

   *(Add `bringup_base:=false` for camera-only desk tests without wheels/LiDAR.)*

2. **Laptop Ubuntu terminal 1 (SSH tunnel):**

   ```bash
   bash connect_robot.sh "$ROBOT" 29091
   ```

3. **Laptop Ubuntu terminal 2 (Node-RED Docker container):**

   ```bash
   cd /mnt/c/dev/profab_project
   mkdir -p outputs/reports
   sudo docker run --rm --pull=never --network host \
     -e TRAINERBOT_ROS_PORT=29091 \
     --mount "type=bind,source=$PWD/outputs/reports,target=/reports" \
     trainerbot-ui:17 --port 1882 --settings /opt/exercise_app/interface/settings.js
   ```

Open **`http://127.0.0.1:1882/dashboard/page1`**. Reports are saved to `outputs/reports/` on **End session**. *(Or run `bash scripts/start_dashboard_native.sh --pi <IP> --lan` on the laptop to host the 2-page UI natively without Docker.)*

---

## Complete Repository & File Map

| Path | Role & Contents |
| --- | --- |
| `trainerbot_rehab/robot/` | On-robot hardware & control nodes: [robot_pid_controller_node.py](trainerbot_rehab/robot/robot_pid_controller_node.py) (20 Hz PID + LiDAR safety), [servo_node.py](trainerbot_rehab/robot/servo_node.py) (50 Hz HW/SW PWM trapezoidal tilt), [mic_node.py](trainerbot_rehab/robot/mic_node.py) (`INMP441` ALSA capture + AGC + echo gate), [speaker_node.py](trainerbot_rehab/robot/speaker_node.py) (`MAX98357A` / ALSA / `espeak-ng` + interrupt). |
| `trainerbot_rehab/laptop/` | Coaching, pose & voice intelligence (now also run natively on Pi): [gemini_live_node.py](trainerbot_rehab/laptop/gemini_live_node.py) (Gemini Live WebSocket + Vosk fallback + honest posture prompts), [rehab_coach_node.py](trainerbot_rehab/laptop/rehab_coach_node.py), [vision_pose_node.py](trainerbot_rehab/laptop/vision_pose_node.py), [voice_commands.py](trainerbot_rehab/laptop/voice_commands.py). |
| `trainerbot_rehab/common/` | Shared utilities: [joint_angles.py](trainerbot_rehab/common/joint_angles.py) (framing & anonymized posture hallmarks), [auto_luminosity.py](trainerbot_rehab/common/auto_luminosity.py) (UVC + <2 ms CLAHE/gamma normalizer), [pid.py](trainerbot_rehab/common/pid.py). |
| `trainerbot_rehab/dashboard/` | Santi's guided Node-RED tab ([flows.json](trainerbot_rehab/dashboard/flows.json)). |
| `exercise_app/` | Assaf's Page 1 exercise system: [exercise_node.py](exercise_app/exercises/exercise_node.py), [exercise_set.py](exercise_app/exercises/exercise_set.py), [arm_tracking.py](exercise_app/exercises/arm_tracking.py), [elbow_angle.py](exercise_app/exercises/elbow_angle.py), [forward_lean_angle.py](exercise_app/exercises/forward_lean_angle.py), [flows.json](exercise_app/interface/flows.json), [join_flows.js](exercise_app/interface/join_flows.js), [Dockerfile](exercise_app/interface/Dockerfile), [exercise_report.js](exercise_app/reports/exercise_report.js). |
| `launch/` | ROS 2 launch definitions: [all_on_bot.launch.py](launch/all_on_bot.launch.py), [robot_bringup.launch.py](launch/robot_bringup.launch.py), [laptop_brain.launch.py](launch/laptop_brain.launch.py). |
| `scripts/` | Deployment & utility scripts: [start_bot_auto.sh](scripts/start_bot_auto.sh), [touch_launcher.py](scripts/touch_launcher.py), [install_touch_service.sh](scripts/install_touch_service.sh), [enable_hw_pwm.sh](scripts/enable_hw_pwm.sh), [stop_system.sh](scripts/stop_system.sh), [reports_http_middleware.js](scripts/reports_http_middleware.js), [nodered_pi_settings.js](scripts/nodered_pi_settings.js), [precache_uk_voice.py](scripts/precache_uk_voice.py), [victory_song.py](scripts/victory_song.py), [start_dashboard_native.sh](scripts/start_dashboard_native.sh), [start_bot_standalone.sh](scripts/start_bot_standalone.sh), [check_pi_memory.sh](scripts/check_pi_memory.sh), [hardware_check.sh](scripts/hardware_check.sh). |
| `config/` | Guided exercise catalog ([exercise_catalog.json](config/exercise_catalog.json)). |
| `docs/` | Hardware schematic & GitHub Pages interactive showcase: [WIRING_AND_SETUP.md](docs/WIRING_AND_SETUP.md), [index.html](docs/index.html), [demo.html](docs/demo.html), [demo.mp4](docs/demo.mp4), [ros_architecture.html](docs/ros_architecture.html), [ros_architecture_preview.svg](docs/ros_architecture_preview.svg). |
| `documents/` | Final presentation ([TrainerBot-ProFab-Assaf-and-Santiago.pptx](documents/TrainerBot-ProFab-Assaf-and-Santiago.pptx)), 10-feature showcase ([TurtleTrainerPolished.mp4](documents/TurtleTrainerPolished.mp4) + [demo_poster.png](documents/demo_poster.png)), assembled preview ([turtletrainer_assembled_preview.jpg](documents/turtletrainer_assembled_preview.jpg)), GitHub QR codes ([qr_github_repo.png](documents/qr_github_repo.png), [qr_github_repo_slide.png](documents/qr_github_repo_slide.png)), and ready-to-print STL housings ([3d_prints/](documents/3d_prints/)). |
| `tests/` & `exercise_app/tests/` | Automated unit, integration, Gemini context, controller, and Node-RED dashboard tests. |

---

## Why These Movements for People with Paraplegia?

Jacobs, Nash and Rusinowski (2001) studied ten men with chronic, complete paraplegia in a 12-week resistance circuit. Their exercises included a **seated lat pulldown** and a **seated dip on a Rickshaw machine**. Strength on those stations increased by 23.2% and 30.2%, respectively. This supports including adapted upper-body pulling and pressing movements in the project. The study used machine resistance, so its results cannot establish that unassisted bar pull-ups or parallel-bar dips are suitable for an individual. [PubMed abstract](https://pubmed.ncbi.nlm.nih.gov/11323537/) · [Study results, Table 3](https://paulogentil.com/pdf/Circuit%20training%20provides%20cardiorespiratory%20and%20strength%20benefits%20in%20persons%20with%20paraplegia.pdf)

Cardús and colleagues (1989) measured the energy demands of chin-ups in a study that included eight men with paraplegia. This gives a bar-based example of the pulling motion. [Cardús et al. on PubMed](https://pubmed.ncbi.nlm.nih.gov/2916929/)

For the dip counting rule, Kawabata and colleagues (2026) scored a parallel-bar dip when a wheelchair racer lowered from extended elbows to 90° and returned to extension. Their participants were competitive athletes with mixed impairments. TrainerBot uses 150° as a camera tolerance for extension. [Dip test protocol, page 5](https://journal.iusca.org/index.php/Journal/article/download/493/562#page=5)

The score describes a **visible bend and return at the elbow** (or hip angle in Seated Forward Lean). A single camera cannot verify chin clearance, load, assistance or shoulder position. The cutoffs are prototype settings in [exercise_set.py](exercise_app/exercises/exercise_set.py); consult a rehabilitation clinician before using the counter clinically.
