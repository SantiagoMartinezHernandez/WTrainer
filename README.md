# TrainerBot on ProFab

Assaf's default dashboard page records **pull-ups, dips and seated forward leans**. Santi's page contains guided exercises, automatic framing, microphone controls and coach feedback. Both pages use the same Pi and camera. The laptop runs Node-RED in Docker and keeps Assaf's session reports. [Assaf's code and a walkthrough of one rep](exercise_app/README.md) · [How the robot connects](ARCHITECTURE.md)

## 1. Build the laptop dashboard

On the **laptop**, use university Wi-Fi for this step. In PowerShell run `wsl -d Ubuntu-24.04` to open Ubuntu. Build the image from the current project folder. It contains both Node-RED pages and the report writer.

```bash
cd /mnt/c/dev/profab_project
sudo docker build -f exercise_app/interface/Dockerfile -t trainerbot-ui:17 .
```

## 2. Connect to the robot on ProFab

End any home demo in its own terminal. If the temporary hotspot helper is open on the Pi, press **Ctrl+C** there. Boot the robot normally near ProFab using its saved Wi-Fi profile. On the **Pi**, log in as `ubuntu` and run `hostname -I`. On the **laptop**, switch Windows Wi-Fi to **ProFab** and stay on it even if Windows says “No internet”.

In the **same laptop Ubuntu terminal** as step 1, enter the address shown on the Pi. The usual lab address is `192.168.1.108`. Enter the robot's Ubuntu password when SSH asks. The command should print `tbot`.

```bash
read -rp "Robot IP on ProFab: " ROBOT
ssh -F tbot.ssh.conf "$ROBOT" hostname
```

If SSH times out, recheck the Pi's address and the Windows Wi-Fi name. A host-key mismatch means the address answered with an unfamiliar identity. Confirm the robot's address and identity before transferring files.

## 3. Install the current exercise code on the Pi

**Laptop Ubuntu, in the same terminal.** The prepared lab archive on Assaf's laptop contains the updated ROS package and the camera model. Copy it over ProFab.

```bash
scp -F tbot.ssh.conf .tmp/trainerbot-lab17.tar.gz "$ROBOT:~/"
```

**On the Pi**, open a fresh terminal. Extract the archive into Assaf's lab workspace and build it using the existing ROS Jazzy and TurtleBot drivers. Santi's normal installation is in a different workspace.

```bash
source /opt/ros/jazzy/setup.bash
source ~/turtlebot3_ws/install/setup.bash
mkdir -p ~/trainerbot-assaf-lab/src/trainerbot_rehab
cd ~/trainerbot-assaf-lab || exit
tar -xzf ~/trainerbot-lab17.tar.gz -C src/trainerbot_rehab &&
colcon build --packages-select trainerbot_rehab
source install/local_setup.bash
ros2 pkg prefix trainerbot_rehab
```

Expect `1 package finished` and `/home/ubuntu/trainerbot-assaf-lab/install/trainerbot_rehab`. **In the same Pi terminal**, check the installed ROS packages and load the included pose model with system Python.

```bash
for pkg in turtlebot3_bringup turtlebot3_node usb_cam compressed_image_transport rosbridge_server rosapi; do ros2 pkg prefix "$pkg"; done
export POSE_LANDMARKER_MODEL_PATH="$HOME/trainerbot-assaf-lab/src/trainerbot_rehab/models/pose_landmarker_lite.task"
export TRAINERBOT_VISION_PYTHON=/usr/bin/python3
"$TRAINERBOT_VISION_PYTHON" -c 'from exercise_app.exercises.exercise_node import ExerciseNode; from trainerbot_rehab.laptop.vision_pose_node import VisionPoseNode; from exercise_app.exercises.arm_tracking import create_pose_detector; create_pose_detector().close(); print("Camera model ready")'
```

Look for a path for each ROS package and **Camera model ready**. If a package or import is missing, see the [Pi dependency notes](docs/WIRING_AND_SETUP.md#use-the-existing-exercise-camera-environment) before starting the demo.

## Start the demo

Keep three terminals open. End any previous robot launch in its own terminal first. The lab dashboard uses laptop ports `1882` and `29091` so you can distinguish it from the older dashboards. The robot uses loopback port `9090`.

1. **Pi, in the same terminal as the model check.** Leave room for the camera tilt's startup sweep. This launch starts the base, camera, pose tracking, controller, coach, audio nodes and ROS bridge. Following starts paused. For subsequent runs, source ROS Jazzy, the TurtleBot workspace and this lab workspace again, along with any camera settings you needed above.

   ```bash
   export ROS_DOMAIN_ID=108
   export TRAINERBOT_ENABLE_GEMINI=0 TRAINERBOT_ENABLE_ONLINE_TTS=0
   ros2 launch trainerbot_rehab all_on_bot.launch.py start_following:=false
   ```

   **For a camera-only first run**, add `bringup_base:=false` to that command if LiDAR is disconnected or you want to score reps before trying the wheels. With no other base launch running, the wheel driver stays off. The camera and its tilt servo still start. When ready for wheel tests, end the session, stop this launch with **Ctrl+C**, reconnect LiDAR while powered down and start the normal launch above.

2. **Laptop Ubuntu, in the same terminal as the transfer.** Once the Pi prints that rosbridge started on port 9090, open the SSH tunnel. Enter the robot's password. The terminal stays open while the connection is live.

   ```bash
   bash connect_robot.sh "$ROBOT" 29091
   ```

3. **Second laptop Ubuntu terminal.** Start the matching dashboard image. The container writes reports as user ID 1000.

   ```bash
   cd /mnt/c/dev/profab_project
   mkdir -p outputs/reports
   sudo docker run --rm --pull=never --network host \
     -e TRAINERBOT_ROS_PORT=29091 \
     --mount "type=bind,source=$PWD/outputs/reports,target=/reports" \
     trainerbot-ui:17 --port 1882 --settings /opt/exercise_app/interface/settings.js
   ```

Open the [lab dashboard](http://127.0.0.1:1882/dashboard/page1). In the Docker terminal, look for `Robot ROS bridge` connected to `ws://127.0.0.1:29091`.

### Test in the lab

1. **Camera and counter.** During a normal launch, choosing **Pull-ups** or **Dips** requests auto-framing and can move the robot. The camera-only launch above lets you check the score with the wheels off. Choose **Pull-ups**, keep one shoulder, elbow and wrist in frame, and straighten that arm to at least 150°. Bend to 90° or less, then straighten again. Expect one rep, a whole-degree gauge reading and an overlay. Repeat with only the other arm visible. A synchronized cycle with both arms visible should add one. Repeat for **Dips**.
2. **Report.** Press **End session**. The preview clears after the set. Look for **Report saved** and open the matching PDF and JSON under `outputs/reports` on the laptop.
3. **Forward lean.** Sit sideways to the camera with your shoulder, hip and knee visible and select **Seated Forward Lean**. The gauge shows the angle at your hip. An upright → lean → upright cycle such as 90° → 60° → 90° should add one rep. End the session to save the report.
4. **LiDAR before wheel tests.** With LiDAR plugged in and the normal launch active, open another terminal on the Pi. Run `source /opt/ros/jazzy/setup.bash`, `export ROS_DOMAIN_ID=108`, then `ros2 topic echo /scan --once --field header --qos-reliability best_effort`. A header confirms a scan reached ROS. If it waits several seconds, press **Ctrl+C**. Without fresh scans, camera tracking can still tilt and turn the robot, but the follower holds forward/reverse speed at zero. Manual steps can still drive and have no LiDAR obstacle check. Use the camera-only launch until scans are available.
5. **Drive and framing.** End the exercise. On clear floor space try **Forward**, **Reverse**, **Left**, **Right** and **Stop** one at a time. Press **Start Auto Framing** while facing the camera with both shoulders visible. Page 1 shows Santi's camera grid with **PI-PID: ON** once the controller enables following. Move to one side to check that the base turns toward you. Press **Pause Auto Framing** to stop wheel tracking. During a set, Page 1 keeps showing the exercise picture and gauge.

During Pull-ups or Dips, the camera should show the room even before anyone steps into view. One visible arm can score a rep. Auto-framing needs both shoulders. If the screen says **No camera update for 5 seconds**, check whether the Pi is producing pictures on `/image_raw/compressed` and then on `/trainerbot/exercises/preview`. A picture with **Pose tracking unavailable** means the camera is delivering images and the pose model needs attention.

## Use the controls

The dashboard menu switches between [Assaf's exercise page](http://127.0.0.1:1882/dashboard/page1) and [Santi's controls](http://127.0.0.1:1882/dashboard/santi). Starting another exercise switches the active set on the robot. Opening a page only changes what you see.

- **Pull-ups and Dips.** The camera needs the shoulder, elbow and wrist of one arm through a complete straighten–bend–straighten cycle. Either arm can score a rep. The gauge shows the angle from a tracked arm. Selecting the exercise requests Santi's auto-framing. **Pause Auto Framing** pauses the wheels during the set, while tilt still centers the camera. Press **End session** when finished.
- **Seated Forward Lean.** Position the camera to see either side of the seated person. The demo counts a rep when the angle between the torso and thigh starts at 85° or more, closes to 65° or less, then opens to 85° or more. For rehabilitation use, have a physiotherapist choose the supported setup and range for the person.
- **Guided exercises on Santi's page.** Choosing left or right elbow flexion, seated shoulder raise, or seated core reach also requests auto-framing, so clear the floor before selecting one. Use **Pause PID** to pause automatic wheel movement during the set. Each exercise has its own joint, thresholds, form cues and target in the [catalog](config/exercise_catalog.json). Reaching the target or pressing **STOP EXERCISE** finishes the guided set.
- **Manual drive.** Hold a direction to drive and release to stop. Forward moves toward the front of the TurtleBot chassis. Left and Right turn it in place. Manual input pauses auto framing. Use **Start Auto Framing** to resume it. Seated Forward Lean keeps the base and camera stationary.
- **Voice and coach on Santi's page.** The microphone switch controls listening. Local recognition needs the offline speech model and a working mic. Voice exercise commands feed the same session as the buttons. Cloud coaching is opt-in and outside the offline demo.

### Advanced Functionalities on the exercise page

**Start Auto Framing** and **Pause Auto Framing** use Santi’s follower. It uses the camera to center a person and LiDAR for distance and obstacle checks. Seated Forward Lean keeps its fixed camera view. **Suggest me a routine (AI)** and **Give more details (AI)** ask the same coach as Santi’s page. With the offline launch above, the replies come from the robot’s built-in responses. **Toggle voice** controls the robot microphone. The separate **AI Voice** switch is reserved for a future independent voice control.

To extend this section in Node-RED, open the **Exercises** tab. The four buttons publish `start_follower`, `stop_follower`, `suggest_routine`, and `more_details` on `/trainerbot/selected_game`. The microphone switch uses `/trainerbot/mic_active`. **Coach response** shows the latest text on `/trainerbot/coach_message`. Santi can send a reply to that topic to display it on both pages.

## Read a report and finish

Each completed rep updates the score on screen. Press **End session** or select a different exercise to finish the current set. Once the laptop receives the finished set, it saves the JSON and PDF together in `outputs/reports/`, even for a set with zero reps. The two files share the set’s ID. Rep duration measures time spent on the rep. The pause measures the gap before it, and the interval measures time between two completions. Camera images are used for the preview.

Press **End session** while the dashboard is connected and wait for **Report saved** before closing it. Press the drive **Stop**, then **Ctrl+C** in the Pi launch, dashboard and SSH terminals. To run Santi's original version later, use his normal launch from a fresh terminal sourcing his workspace.

## Change the dashboard

Open the [lab Node-RED editor](http://127.0.0.1:1882/) on the laptop. Select the tab you edited, then choose **Export → Current flow**. Save Assaf's tab as [exercise_app/interface/flows.json](exercise_app/interface/flows.json) or Santi's tab as [trainerbot_rehab/dashboard/flows.json](trainerbot_rehab/dashboard/flows.json). Rebuild the dashboard image. A deploy inside the temporary container lasts until the container exits.

### Recreate the offline Pi bundle after robot edits

In **laptop Ubuntu**, run this from the repository root. Put the existing pose model in `models/pose_landmarker_lite.task`. The archive includes your local edits to tracked package files. After adding a new source file, stage it so `git ls-files` includes it. Copy and build the new archive as in step 3.

```bash
mkdir -p .tmp
git ls-files -z -- setup.py setup.cfg package.xml resource launch config trainerbot_rehab exercise_app/__init__.py exercise_app/exercises ':!trainerbot_rehab/dashboard' |
  tar -czf .tmp/trainerbot-lab17.tar.gz --null -T - models/pose_landmarker_lite.task
```

### Why these movements for people with paraplegia?

Jacobs, Nash and Rusinowski (2001) studied ten men with chronic, complete paraplegia in a 12-week resistance circuit. Their exercises included a **seated lat pulldown** and a **seated dip on a Rickshaw machine**. Strength on those stations increased by 23.2% and 30.2%, respectively. This supports including adapted upper-body pulling and pressing movements in the project. The study used machine resistance, so its results cannot establish that unassisted bar pull-ups or parallel-bar dips are suitable for an individual. [PubMed abstract](https://pubmed.ncbi.nlm.nih.gov/11323537/) · [Study results, Table 3](https://paulogentil.com/pdf/Circuit%20training%20provides%20cardiorespiratory%20and%20strength%20benefits%20in%20persons%20with%20paraplegia.pdf)

Cardús and colleagues (1989) measured the energy demands of chin-ups in a study that included eight men with paraplegia. This gives a bar-based example of the pulling motion. [Cardús et al. on PubMed](https://pubmed.ncbi.nlm.nih.gov/2916929/)

For the dip counting rule, Kawabata and colleagues (2026) scored a parallel-bar dip when a wheelchair racer lowered from extended elbows to 90° and returned to extension. Their participants were competitive athletes with mixed impairments. TrainerBot uses 150° as a camera tolerance for extension. [Dip test protocol, page 5](https://journal.iusca.org/index.php/Journal/article/download/493/562#page=5)

The score describes a **visible bend and return at the elbow**. A single camera cannot verify chin clearance, load, assistance or shoulder position. The two cutoffs are demo settings in [exercise_set.py](exercise_app/exercises/exercise_set.py). Select an exercise setup and range with the participant and their rehabilitation clinician before using the counter for rehabilitation.
