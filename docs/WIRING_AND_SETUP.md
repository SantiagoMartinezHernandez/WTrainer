# Santi's hardware notes

The diagram below records the wiring from Santi's WTrainer snapshot. The lab robot already has device settings. Confirm the installed microphone, speaker and servo variant with Santi before changing physical connections. A passive speaker requires a suitable audio output or amplifier. Keep the INMP441 on 3.3 V and the PWM servo signal on GPIO 12 when using I2S.

### Wiring Diagram

```text
                       Raspberry Pi 4 / 3B+ 40-Pin Header
                      +-----------------------------------+
   3.3V (INMP441 VDD) |  1 (3.3V)            (5V)      2  | -> PAM8403 Amp 5V / Servo +5V
                      |  3 (GPIO 2)          (5V)      4  |
                      |  5 (GPIO 3)          (GND)     6  | -> Common GND (Mic + Amp + Servo)
                      |  7 (GPIO 4)          (TX)      8  |
                      |  9 (GND)             (RX)     10  |
                      | 11 (GPIO 17)         (GPIO18) 12  | -> INMP441 SCK (I2S BCLK)
                      | ...                           ... |
                      | 31 (GPIO 6)          (GPIO12) 32  | -> Servo Signal (PWM)
                      | 33 (GPIO 13)         (GND)    34  |
                      | 35 (GPIO 19)         (GPIO16) 36  | -> Pin 35 = INMP441 WS (I2S LRCLK)
                      | 37 (GPIO 26)         (GPIO20) 38  | -> Pin 38 = INMP441 SD (I2S Data)
                      | 39 (GND)             (GPIO21) 40  |
                      +-----------------------------------+

   Pi 3.5 mm Audio Jack  --->  [PAM8403 3W 4Ω Mini Amp]  --->  APKLVSR 2-Wire Speaker (+ / -)
    (Driverless ALSA)          (Powered from Pin 2 & 6)
```

### Pin-by-Pin Table

| Component | Module Pin | Pi Connection | BCM / Port | Notes |
| :--- | :--- | :--- | :--- | :--- |
| **INMP441 Mic** | `VDD` | Pin 1 | `3.3V` | **3.3V only** (never 5V) |
| **INMP441 Mic** | `GND` | Pin 6 or 9 | `GND` | Common ground |
| **INMP441 Mic** | `L/R` | Pin 6 or 9 | `GND` | Selects Left channel |
| **INMP441 Mic** | `SCK` | Pin 12 | `GPIO 18` | I2S Bit Clock |
| **INMP441 Mic** | `WS` | Pin 35 | `GPIO 19` | I2S Frame Clock |
| **INMP441 Mic** | `SD` | Pin 38 | `GPIO 20` | I2S Data In |
| **APKLVSR 2-Wire Speaker** | `+` / `-` | PAM8403 amplifier output `L+`/`L-` | Pi audio jack feeds the amplifier input | Confirm which amplifier is installed on the lab robot. |
| **Camera PWM Servo** *(if not Dynamixel)* | Signal | Pin 32 | `GPIO 12` | `servo_type:=pwm` (`VCC` → Pin 4, `GND` → Pin 14) |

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
