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
    C -->|stationary mode for Page 1 sets| M
    CAMERA -->|image_raw/compressed| A
    CAMERA -->|image_raw/compressed| V
    A -->|frame| T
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
| `/trainerbot/exercises/session` | Each record updates the score. The finished record also goes to the report writer. |
| `/trainerbot/manual_drive` | The manual-drive buttons on Page 1 connect to the robot’s wheel controller. |

The [exercise walkthrough](exercise_app/README.md) follows one set from the camera to a saved PDF. [Santi’s dashboard](trainerbot_rehab/dashboard/flows.json) and [guided coach](trainerbot_rehab/laptop/rehab_coach_node.py) continue to handle his exercises, voice and framing. The Pi runs the ROS nodes, and Node-RED runs on the laptop through the [SSH connection](README.md).

Assaf’s last dashboard before integration is in commit `f3dfdf2`. The first combined version is `329e097`. Santi’s original WTrainer code is at [his baseline commit](https://github.com/SantiagoMartinezHernandez/WTrainer/commit/67fd0fbf2afa193e8aae6fc7e60c1b774edb1baa).
