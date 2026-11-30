# The elbow game, from camera to report

Open [exercise_node.py](exercises/exercise_node.py) and find `process_and_publish_camera_frame`. This is the same place to start as in commit `2d0a99e`. For every valid picture, the exercise now does this:

```python
angle = measure_angle_and_draw_arm(camera_frame, self.pose_detector)
if self.current_set.count_rep_if_complete(angle):
    self.publish_score()
```

The first line is the original game. It gets the angle and draws the green arm. The next two lines use that same reading to update one set. Farther down, `publish_preview` sends the annotated picture and its angle to the dashboard.

## Your original three files

| File | What happens there |
| --- | --- |
| [exercise_node.py](exercises/exercise_node.py) | Starts or ends a set when the exercise choice changes. Passes each camera frame through the game and sends results to Page 1. |
| [arm_tracking.py](exercises/arm_tracking.py) | `measure_angle_and_draw_arm` finds the visible left shoulder, elbow and wrist with MediaPipe, measures the angle and draws the arm. |
| [elbow_angle.py](exercises/elbow_angle.py) | The original calculation. It takes three pixel coordinates and returns the angle at the middle one, the elbow. |

One detail changed when the robot became shared. Previously `camera_capture.read()` read directly from the USB camera. Now one camera driver opens it for both pages. Your `on_frame` receives a JPEG on `/image_raw/compressed`, decodes it with OpenCV and calls the same frame-processing step. ROS delivers frames as they arrive, so the game no longer polls the camera in a loop.

## What recording adds

**One object per set.** [ExerciseSet](exercises/exercise_set.py) remembers the movement so far. At 160° the arm is straight. At 85° it is bent. At 155° it is straight again, so the set records one rep and its timing. Holding the bend adds no reps. If the arm disappears, the next visible movement starts a fresh cycle.

**Two states for the dashboard.** On start and after each completed rep, `publish_score()` sends an `active` record to [Page 1 in Node-RED](interface/flows.json) to update the score. When the user presses **End session** or picks a different exercise, `finish_set()` sends one `finished` record with all the reps. Page 1 shows the final score, and [exercise_report.js](reports/exercise_report.js) saves the JSON and PDF on the laptop. Picking another exercise then starts a fresh set at zero. A repeated selection for the already active set keeps its score.

| ROS topic | Why your part uses it |
| --- | --- |
| `/trainerbot/selected_game` → `/trainerbot/active_exercise` | The button requests a choice. The robot confirms it so both pages agree and the wheels stay stationary during Page 1 sets. |
| `/image_raw/compressed` | Input camera pictures. Your code works out the angle. |
| `/trainerbot/exercises/preview` | Output picture and angle for the gauge. |
| `/trainerbot/exercises/session` | Output score and timings for the display and report. |

You can work on these files without importing any of Santi’s Python modules. Manual drive has its own path. The [project README](../README.md) covers running the demo.

## Seated Forward Lean

[forward_lean_angle.py](exercises/forward_lean_angle.py) uses the visible left shoulder, hip and knee. It measures the shoulder-to-hip line from vertical. The knee tells it which direction counts as forward. The overlay shows the same torso line the measurement uses.

Sit in the starting posture before pressing **Seated Forward Lean**. The elbow game saves the first clear torso angle and subtracts it from later readings. The same `ExerciseSet` method counts **start → forward target → return**. With the demo settings, **0° → 22° → 3°** earns one rep. Losing tracking resets the unfinished rep. The set keeps its original zero, and a new set takes a new reading. The score and timings take the same path to Node-RED and the report writer.

## Try the recording part with the camera off

Run this in Python from the repository root:

```python
from exercise_app.exercises.exercise_set import ExerciseSet

my_set = ExerciseSet("dip")
for angle in [160, 85, 155]:
    print(my_set.count_rep_if_complete(angle))  # False, False, True
print(my_set.to_record(finished=True)["rep_count"])  # 1
```
