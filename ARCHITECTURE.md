# How the two dashboards share TrainerBot

One ROS driver opens the physical camera. One shared selection tells the robot which exercise to run. Each exercise page owns its own image processing and results.

```mermaid
flowchart TD
    UI["Page 1 · Pull-ups, Dips, Seated Forward Lean"]
    S["Santi’s dashboard or voice"]
    C["Shared exercise selection · robot coach"]
    CAMERA["USB camera driver · JPEG frames"]
    A["Assaf’s exercise_node.py · OpenCV decodes JPEG"]
    T["Elbow or forward lean tracking · landmarks, angle, overlay"]
    E["Assaf’s ExerciseSet · reps and timing"]
    D["Page 1 · preview, gauge and score"]
    R["Assaf’s report writer · local JSON and PDF"]
    V["Santi’s guided vision and coaching"]
    M["Robot wheel controller"]
    UI -->|selected_game| C
    S --> C
    C -->|active_exercise| A
    C -->|active_exercise| V
    C -->|follow_enable · start or pause wheel tracking| M
    CAMERA -->|image_raw/compressed| A
    CAMERA -->|image_raw/compressed| V
    A -->|frame| T
    T -->|target_observation · shoulders during pull-ups and dips| M
    V -->|target_observation · idle or guided exercise| M
    T -->|angle| E
    T -->|exercise preview| D
    E -->|session record| D
    D -->|finished set only| R
```

The diagram abbreviates ROS topic names. The exercise node publishes the tracker and set outputs to the dashboard.

| Shared input or output | Purpose |
| --- | --- |
| `/image_raw/compressed` | The camera driver publishes one stream. Assaf’s node processes it during a Page 1 set. Santi’s node handles guided vision outside those sets. |
| `/trainerbot/selected_game` → `/trainerbot/active_exercise` | Dashboard buttons request a selection. The coach announces the active choice to both exercise systems and the wheel controller. |
| `/trainerbot/exercises/preview` | Assaf’s annotated image and measured angle go to Page 1. |
| `/trainerbot/follow_enable` → `/trainerbot/follow_active` | The coach requests following. The controller confirms its actual mode so Santi’s camera overlay shows the wheel controller’s state. |
| `/trainerbot/elbow_preview` | Santi’s dashboard shares its existing framing picture with Page 1 through a Node-RED link while following outside an exercise. |
| `/trainerbot/exercises/session` | Each record updates the score. The finished record also goes to the report writer. |
| `/trainerbot/base_drive` | Page 1 sends chassis speeds to the wheel controller while a drive button is held. Releasing it sends zero. Santi’s camera-relative step input remains on `/trainerbot/manual_drive`. |
| `/trainerbot/target_observation` | During pull-ups and dips the exercise node uses its existing pose detection to send the shoulder midpoint and width. Santi’s vision node supplies these in idle or guided mode. The controller checks the session ID before using them. |

The [exercise walkthrough](exercise_app/README.md) follows one set from the camera to a saved PDF. [Santi’s dashboard](trainerbot_rehab/dashboard/flows.json) and [guided coach](trainerbot_rehab/laptop/rehab_coach_node.py) continue to handle his exercises, voice and framing. The Pi runs the ROS nodes, and Node-RED runs on the laptop through the [SSH connection](README.md).

Assaf’s last dashboard before integration is in commit `f3dfdf2`. The first combined version is `329e097`. Santi’s original WTrainer code is at [his baseline commit](https://github.com/SantiagoMartinezHernandez/WTrainer/commit/67fd0fbf2afa193e8aae6fc7e60c1b774edb1baa).
