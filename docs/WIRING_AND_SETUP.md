# Hardware Wiring & Setup Guide

The diagram and table below document the assembled standalone **TurtleTrainer / TrainerBot** hardware on the Raspberry Pi 4 (4 GB RAM, TurtleBot3 Burger + LDS-03 LiDAR + custom 3D-printed tilt camera mount). Audio output runs digitally over I2S (`MAX98357A` Class-D amplifier) alongside the `INMP441` I2S microphone, freeing Pi hardware PWM0 (`GPIO 12`, Pin 32) for zero-jitter camera tilt control (`scripts/enable_hw_pwm.sh`). Keep the `INMP441` and `TTP223` capacitive touch sensor strictly on **3.3 V** logic.

### Wiring Diagram

```text
                       Raspberry Pi 4 40-Pin GPIO Header
                      +-----------------------------------+
   3.3V (Mic + Touch) |  1 (3.3V)            (5V)      2  | -> 5V 3x3 Breakout Bus (OpenCR / Servo / MAX98357A)
                      |  3 (GPIO 2)          (5V)      4  | -> 5V 3x3 Breakout Bus
                      |  5 (GPIO 3)          (GND)     6  | -> Common GND (Mic + Amp + Servo + Touch)
                      |  7 (GPIO 4)          (TX)      8  |
                      |  9 (GND)             (RX)     10  |
   TTP223 Touch OUT   | 11 (GPIO 17)         (GPIO18) 12  | -> Shared I2S BCLK (INMP441 SCK + MAX98357A BCLK)
                      | 13 (GPIO 27)         (GND)    14  | -> Common GND
                      | 15 (GPIO 22)         (GPIO23) 16  |
   TTP223 Touch VDD   | 17 (3.3V)            (GPIO24) 18  |
                      | ...                           ... |
                      | 25 (GND)             (GPIO8)  24  |
                      | ...                           ... |
                      | 31 (GPIO 6)          (GPIO12) 32  | -> Camera Tilt Servo Signal (Linux HW PWM0)
                      | 33 (GPIO 13)         (GND)    34  |
   I2S Frame Clock    | 35 (GPIO 19)         (GPIO16) 36  | -> Pin 35 = Shared I2S LRCLK / WS (Mic WS + Amp LRC)
                      | 37 (GPIO 26)         (GPIO20) 38  | -> Pin 38 = INMP441 SD (I2S Data In)
                      | 39 (GND)             (GPIO21) 40  | -> Pin 40 = MAX98357A DIN (I2S Data Out)
                      +-----------------------------------+

   Pi I2S Audio (GPIO 18/19/21) ---> [MAX98357A Class-D Amp] ---> 4Ω Speaker (+ / -)
                                       (Powered from 5V 3x3 breakout bus)

   5V 3x3 Improvised Breakout Bus: Distributes Pi Pins 2/4 (5V) + GND across
   OpenCR / motor driver, Camera Tilt Servo VCC, and MAX98357A VIN cleanly.
```

### Pin-by-Pin Table

| Component | Module Pin | Pi Connection | BCM / Port | Notes |
| :--- | :--- | :--- | :--- | :--- |
| **5V 3×3 Breakout Bus** | Bus `+5V` / `GND` | Pins 2, 4 / Pin 6 | `5V` / `GND` | Splits 5 V rail safely across OpenCR, tilt servo, and `MAX98357A` |
| **INMP441 I2S Mic** | `VDD` | Pin 1 | `3.3V` | **3.3 V only** (never 5 V) |
| **INMP441 I2S Mic** | `GND` | Pin 6 or 9 | `GND` | Common ground |
| **INMP441 I2S Mic** | `L/R` | Pin 6 or 9 | `GND` | Selects Left channel |
| **INMP441 I2S Mic** | `SCK` | Pin 12 | `GPIO 18` | Shared I2S Bit Clock (`BCLK`) |
| **INMP441 I2S Mic** | `WS` | Pin 35 | `GPIO 19` | Shared I2S Frame Clock (`LRCLK`) |
| **INMP441 I2S Mic** | `SD` | Pin 38 | `GPIO 20` | I2S Data In (`arecord`) |
| **MAX98357A Class-D Amp** | `VIN` / `GND` | 5V Breakout / Pin 6 | `5V` / `GND` | Powered via 5 V 3×3 breakout bus |
| **MAX98357A Class-D Amp** | `BCLK` | Pin 12 | `GPIO 18` | Shared I2S Bit Clock |
| **MAX98357A Class-D Amp** | `LRC` | Pin 35 | `GPIO 19` | Shared I2S Frame Clock |
| **MAX98357A Class-D Amp** | `DIN` | Pin 40 | `GPIO 21` | I2S Data Out (`aplay`, VoiceHAT / I2S overlay) |
| **Speaker** | `+` / `-` | `MAX98357A` screw terminal | Amp output | 4 Ω speaker driven by Class-D stage |
| **TTP223 Touch Button** | `VDD` / `GND` | Pin 17 / Pin 25 | `3.3V` / `GND` | Use **3.3 V** so `OUT` stays Pi-safe 3.3 V logic |
| **TTP223 Touch Button** | `OUT` | Pin 11 | `GPIO 17` | Tap to boot (`start_bot_auto.sh`), 3 s hold to stop (`stop_system.sh`) |
| **Camera Tilt Servo** | Signal | Pin 32 | `GPIO 12` | Hardware PWM0 (`scripts/enable_hw_pwm.sh`); `VCC` → 5V Bus, `GND` → Pin 14 |

## Optional deployment choices

The [main demo](../README.md#start-the-demo) uses the Pi for ROS and the laptop for the dashboard. With a working Pi speaker, audio plays on the Pi. To borrow a laptop speaker or run perception on another machine, Santi's separate hardware and laptop launches are included. Use the same ROS domain and a network where the two native ROS installations can discover each other. Run a single owner for each device.

- To borrow **only the laptop speaker**, add `enable_speaker:=false` to the Pi's `all_on_bot.launch.py` command. On a ROS laptop with this package installed, source its overlay, set `export ROS_DOMAIN_ID=108`, and run `ros2 run trainerbot_rehab speaker_node`. The SSH tunnel carries the dashboard connection. Audio in this mode also requires ROS discovery between machines.
- In split mode, start `ros2 launch trainerbot_rehab robot_bringup.launch.py` on the Pi and `ros2 launch trainerbot_rehab laptop_brain.launch.py` on the ROS laptop. The latter starts the bridge and the laptop speaker. The dashboard can connect to that local bridge directly.
- For the Pi launch options, use `ros2 launch trainerbot_rehab all_on_bot.launch.py --show-args`. The hardware launch accepts the ALSA devices and servo type. Retain the lab's working values.
- For a local audio device inventory, `arecord -l` and `aplay -l` list inputs and outputs. The device list alone does not verify playback or recording.
- Local voice recognition requires Vosk and its local speech model. Voice recognition, speech playback, and optional online coaching are separate features. The default exercise and report workflow runs offline.

## Use the existing exercise camera environment

The prepared lab archive supplies the exercise code and pose model. The lab Pi supplies ROS 2 Jazzy, `colcon`, the TurtleBot base and sensor drivers. Keep the robot's working `TURTLEBOT3_MODEL` and `LDS_MODEL` settings. For this Burger, `echo "$TURTLEBOT3_MODEL"` normally prints `burger`.

If the [lab package check](../README.md#3-install-the-current-exercise-code-on-the-pi) reports a missing camera or bridge package, the corresponding Ubuntu packages are `ros-jazzy-usb-cam`, `ros-jazzy-compressed-image-transport`, `ros-jazzy-rosbridge-server` and `ros-jazzy-rosapi`. Use `sudo apt install PACKAGE` for the missing dependency on a connection with internet and the ROS Jazzy package repository configured. Switch back to ProFab for the demo. For a missing TurtleBot package, first source the existing `~/turtlebot3_ws/install/setup.bash` and repeat the check.

First run the system Python model check in the [lab instructions](../README.md#3-install-the-current-exercise-code-on-the-pi). If it fails and this Pi has the earlier camera virtual environment, try its interpreter in the same sourced Pi terminal.

```bash
export TRAINERBOT_VISION_PYTHON="$HOME/trainerbot-elbow/.venv-compat/bin/python"
export TRAINERBOT_VISION_LIBS="$HOME/trainerbot-elbow/native/usr/lib/aarch64-linux-gnu"
LD_LIBRARY_PATH="$TRAINERBOT_VISION_LIBS:$LD_LIBRARY_PATH" "$TRAINERBOT_VISION_PYTHON" -c 'from exercise_app.exercises.exercise_node import ExerciseNode; from trainerbot_rehab.laptop.vision_pose_node import VisionPoseNode; from exercise_app.exercises.arm_tracking import create_pose_detector; create_pose_detector().close(); print("Camera model ready")'
```

After **Camera model ready**, run the normal Pi launch in that terminal. These settings select the Python interpreter and libraries for both vision nodes. If the lab model lives elsewhere, set `POSE_LANDMARKER_MODEL_PATH` to its existing local `.task` file before the check. For offline speech, the default Vosk model folder is `~/.cache/trainerbot_vosk/model`. An alternate folder can be selected with `VOSK_MODEL_PATH`.

The original [WTrainer repository](https://github.com/SantiagoMartinezHernandez/WTrainer) contains Santi's hardware setup history.
