# TrainerBot on ProFab

Assaf's default dashboard page records **pull-ups, dips and seated forward leans**. Santi's page contains guided exercises, automatic framing, microphone controls and coach feedback. Both pages use the same Pi and camera. The laptop runs Node-RED in Docker and keeps Assaf's session reports. [Assaf's code and a walkthrough of one rep](exercise_app/README.md) · [How the robot connects](ARCHITECTURE.md)

## Prepare the laptop

In Ubuntu 24.04 (WSL 2 on Windows), open this repository. On the lab laptop it is at `/mnt/c/dev/profab_project`. With Docker installed, build once while you have internet. Rebuild after exporting an edited flow or changing the report writer.

```bash
sudo docker build -f exercise_app/interface/Dockerfile -t trainerbot-ui:16 .
```

## Prepare the integrated Pi version once

Coordinate the first hardware run with Santi. Use the Pi's working ROS 2 Jazzy, TurtleBot3, USB camera and MediaPipe setup. The integrated version uses its own ROS workspace. To transfer the **committed version** over ProFab, run these commands in **Ubuntu on the laptop** from the repository root. The first command prints the version you are sending.

```bash
git log -1 --oneline
git archive HEAD | ssh -F tbot.ssh.conf tbot-elbow 'mkdir -p ~/trainerbot-integration/src/trainerbot_rehab && tar -xf - -C ~/trainerbot-integration/src/trainerbot_rehab'
```

**On the Pi**, build the package in the new workspace. The original TurtleBot workspace supplies the base driver. The last command should print a path under `~/trainerbot-integration/install`.

```bash
source /opt/ros/jazzy/setup.bash
source ~/turtlebot3_ws/install/setup.bash
cd ~/trainerbot-integration
colcon build --packages-select trainerbot_rehab
source install/local_setup.bash
ros2 pkg prefix trainerbot_rehab
```

The Pi needs working `usb_cam`, `turtlebot3_bringup`, `rosbridge_server` and `rosapi`. Page 1 uses OpenCV, the MediaPipe Tasks API and the original local model at `~/trainerbot-elbow/models/pose_landmarker_lite.task`. If the model lives elsewhere, set `POSE_LANDMARKER_MODEL_PATH` before launching. See the [hardware and optional audio notes](docs/WIRING_AND_SETUP.md).

## Start the demo

Connect the laptop to **ProFab**. Start one copy of the robot stack and one dashboard. If Santi's demo or the old base launch is active, coordinate a normal shutdown in its own terminal first. Keep these three terminals open.

1. **On the Pi**, open a terminal for the integrated version. This launch starts the TurtleBot base, USB camera, pose tracking, wheel and tilt controller, coach, audio nodes and ROS bridge.

   ```bash
   source ~/turtlebot3_ws/install/setup.bash
   source ~/trainerbot-integration/install/local_setup.bash
   export ROS_DOMAIN_ID=108
   TRAINERBOT_ENABLE_GEMINI=0 TRAINERBOT_ENABLE_ONLINE_TTS=0 ros2 launch trainerbot_rehab all_on_bot.launch.py
   ```

2. **In Ubuntu on the laptop**, open the repository and connect the dashboard to the Pi. Enter the Pi password in this terminal. If SSH times out, check the laptop Wi-Fi and run `hostname -I` on the Pi. The saved ProFab address is `192.168.1.108`. For a different address, use `bash connect_robot.sh <robot-ip>`.

   ```bash
   bash connect_robot.sh
   ```

3. **In a second Ubuntu terminal on the laptop**, from the repository root, start the dashboard. The container writes reports as user ID 1000. Use a folder writable by that user.

   ```bash
   mkdir -p outputs/reports
   sudo docker run --rm --pull=never --network host \
     --mount "type=bind,source=$PWD/outputs/reports,target=/reports" trainerbot-ui:16
   ```

Open the [TrainerBot dashboard](http://127.0.0.1:1880/dashboard/page1). For a first lab check, leave the robot stationary, choose **Pull-ups**, straighten both arms, bend them and straighten them again. Press **End session**. Check the gauge, score, preview and saved report before testing manual drive in clear space.

## Use the controls

The dashboard menu switches between [Assaf's exercise page](http://127.0.0.1:1880/dashboard/page1) and [Santi's controls](http://127.0.0.1:1880/dashboard/santi). Starting another exercise switches the active set on the robot. Opening a page only changes what you see.

- **Pull-ups and Dips.** Position the camera so it can see both shoulders, elbows and wrists throughout the movement. A rep starts when both elbows reach at least 150°, continues when both reach 90° or less, and finishes when both return to at least 150°. If either arm disappears, start a fresh cycle. The gauge shows the left elbow and the camera panel shows both angles. The base stays stationary. Press **End session** when finished.
- **Seated Forward Lean.** Start in your usual upright seated position with the camera fixed to your left and your shoulder, hip and knee visible. The first clear frame marks zero. The demo counts a rep after leaning forward at least 20° and returning within 5° of the starting posture. For rehabilitation use, have a physiotherapist choose the supported setup and range for the person.
- **Guided exercises on Santi's page.** Choosing left or right elbow flexion, seated shoulder raise, or seated core reach also requests auto-framing, so clear the floor before selecting one. Use **Pause PID** to pause automatic wheel movement during the set. Each exercise has its own joint, thresholds, form cues and target in the [catalog](config/exercise_catalog.json). Reaching the target or pressing **STOP EXERCISE** finishes the guided set.
- **Manual drive.** A drive button requests a short movement. Release the button or press the drive **Stop** to end the step. A held button times out after half a second. Auto-framing has its own start and pause controls on Santi's page. Pause follow before finishing the demo.
- **Voice and coach on Santi's page.** The microphone switch controls listening. Local recognition needs the offline speech model and a working mic. Voice exercise commands feed the same session as the buttons. Cloud coaching is opt-in and outside the offline demo.

### Advanced Functionalities on the exercise page

**Start Auto Framing** and **Pause Auto Framing** use Santi’s existing follower. Start can move the base. The coach blocks it during a stationary exercise. **Suggest me a routine (AI)** and **Give more details (AI)** ask the same coach as Santi’s page. With the offline launch above, the replies come from the robot’s built-in responses. **Toggle voice** controls the robot microphone. The separate **AI Voice** switch is reserved for a future independent voice control.

To extend this section in Node-RED, open the **Exercises** tab. The four buttons publish `start_follower`, `stop_follower`, `suggest_routine`, and `more_details` on `/trainerbot/selected_game`. The microphone switch uses `/trainerbot/mic_active`. **Coach response** shows the latest text on `/trainerbot/coach_message`. Santi can send a reply to that topic to display it on both pages.

## Read a report and finish

Each completed rep updates the score on screen. Press **End session** or select a different exercise to finish the current set. Once the laptop receives the finished set, it saves the JSON and PDF together in `outputs/reports/`, even for a set with zero reps. The two files share the set’s ID. Rep duration measures time spent on the rep. The pause measures the gap before it, and the interval measures time between two completions. Camera images are used for the preview.

Press **End session** while the dashboard is connected and wait for **Report saved** before closing it. Pause follow, release any drive button, then press **Ctrl+C** in the Pi launch, dashboard and SSH terminals. To run Santi's original version later, use his normal launch from a fresh terminal sourcing his workspace.

## Change the dashboard

Open the [Node-RED editor](http://127.0.0.1:1880/) on the laptop. Select the tab you edited, then choose **Export → Current flow**. Save Assaf's tab as [exercise_app/interface/flows.json](exercise_app/interface/flows.json) or Santi's tab as [trainerbot_rehab/dashboard/flows.json](trainerbot_rehab/dashboard/flows.json). Rebuild the dashboard image. A deploy inside the temporary container lasts until the container exits.

### Why these movements for people with paraplegia?

Jacobs, Nash and Rusinowski (2001) studied ten men with chronic, complete paraplegia in a 12-week resistance circuit. Their exercises included a **seated lat pulldown** and a **seated dip on a Rickshaw machine**. Strength on those stations increased by 23.2% and 30.2%, respectively. This supports including adapted upper-body pulling and pressing movements in the project. The study used machine resistance, so its results cannot establish that unassisted bar pull-ups or parallel-bar dips are suitable for an individual. [PubMed abstract](https://pubmed.ncbi.nlm.nih.gov/11323537/) · [Study results, Table 3](https://paulogentil.com/pdf/Circuit%20training%20provides%20cardiorespiratory%20and%20strength%20benefits%20in%20persons%20with%20paraplegia.pdf)

Cardús and colleagues (1989) measured the energy demands of chin-ups in a study that included eight men with paraplegia. This gives a bar-based example of the pulling motion. [Cardús et al. on PubMed](https://pubmed.ncbi.nlm.nih.gov/2916929/)

For the dip counting rule, Kawabata and colleagues (2026) scored a parallel-bar dip when a wheelchair racer lowered from extended elbows to 90° and returned to extension. Their participants were competitive athletes with mixed impairments. TrainerBot uses 150° as a camera tolerance for extension. [Dip test protocol, page 5](https://journal.iusca.org/index.php/Journal/article/download/493/562#page=5)

The score describes a **visible bend and return of both elbows**. A single camera cannot verify chin clearance, load, assistance or shoulder position. The two cutoffs are demo settings in [exercise_set.py](exercise_app/exercises/exercise_set.py). Select an exercise setup and range with the participant and their rehabilitation clinician before using the counter for rehabilitation.
