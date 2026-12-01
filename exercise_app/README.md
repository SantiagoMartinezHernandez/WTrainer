# The elbow game, from camera to report

Open [exercise_node.py](exercises/exercise_node.py) and find `process_and_publish_camera_frame`. This is the same place to start as in commit `2d0a99e`. For pull-ups and dips, each frame goes through these steps:

```python
person = detect_person(camera_frame, self.pose_detector, self.last_frame_ms)
self.publish_framing(person)
left, right = measure_elbow_angles_and_draw_arms(camera_frame, person)
if self.current_set.count_rep_if_complete(left, right):
    self.publish_score()
```

MediaPipe uses each frame’s timestamp to track the person between pictures. Santi’s controller uses the two shoulders to frame the person. The exercise checks each visible shoulder, elbow and wrist to count reps. One visible arm is enough to score. The Pi sends up to ten annotated JPEGs per second to the dashboard. The gauge shows the left elbow when available and otherwise the right, rounded to whole degrees on the laptop.

## Your original three files

| File | What happens there |
| --- | --- |
| [exercise_node.py](exercises/exercise_node.py) | Starts or ends a set when the exercise choice changes. Passes each camera frame through the game and sends results to Page 1. |
| [arm_tracking.py](exercises/arm_tracking.py) | Finds both shoulders, elbows and wrists with MediaPipe and measures the angle at each elbow. |
| [elbow_angle.py](exercises/elbow_angle.py) | The original calculation. It takes three pixel coordinates and returns the angle at the middle one, the elbow. |

One detail changed when the robot became shared. Previously `camera_capture.read()` read directly from the USB camera. Now one camera driver opens it for both pages. Your `on_frame` receives a JPEG on `/image_raw/compressed`, decodes it with OpenCV and calls the same frame-processing step. ROS delivers frames as they arrive, so the game no longer polls the camera in a loop.

## What recording adds

**One object per set.** [ExerciseSet](exercises/exercise_set.py) remembers each visible elbow’s progress. An elbow must straighten to at least 150°, bend to 90° or less and straighten again. Whichever side finishes first earns one rep for the set. Losing sight of that side breaks its unfinished movement. The other side can still complete its own cycle. When both arms move together, the counter records one rep.

**Two states for the dashboard.** On start and after each completed rep, `publish_score()` sends an `active` record to [Page 1 in Node-RED](interface/flows.json) to update the score. When the user presses **End session** or picks a different exercise, `finish_set()` sends one `finished` record with all the reps. Page 1 shows the final score, and [exercise_report.js](reports/exercise_report.js) saves the JSON and PDF on the laptop. Picking another exercise then starts a fresh set at zero. A repeated selection for the already active set keeps its score.

| ROS topic | Why your part uses it |
| --- | --- |
| `/trainerbot/selected_game` → `/trainerbot/active_exercise` | The button requests a choice. The coach tells both pages and the controller which exercise is active. Pull-ups and dips also start the follower. Seated Forward Lean keeps its camera fixed. |
| `/image_raw/compressed` | Input camera pictures. Your code works out the angle. |
| `/trainerbot/target_observation` | During pull-ups and dips, the exercise sends the shoulder midpoint and width to Santi’s controller. It also tells the controller when it loses the shoulders. |
| `/trainerbot/exercises/preview` | Output picture and angle for the gauge. |
| `/trainerbot/exercises/session` | Output score and timings for the display and report. |

The shared [framing calculation](../trainerbot_rehab/common/joint_angles.py) builds the same observation for both exercise systems. Santi’s controller decides how to move the wheels and tilt the camera. The [project README](../README.md) covers running the demo.

## Seated Forward Lean

[forward_lean_angle.py](exercises/forward_lean_angle.py) uses the shoulder, hip and knee on the same side of the body. Either side can face the camera. The angle is at the hip, between the torso and the thigh. Sitting upright with the thigh horizontal gives about 90°. Leaning toward the knee closes the angle.

Select **Seated Forward Lean**. The gauge shows the measured hip angle as soon as all three joints are visible. The same `ExerciseSet` method used for arms counts **upright → lean → upright**. The demo thresholds are 85° or more, 65° or less, then 85° or more. For example, **90° → 60° → 90°** earns one rep. The score and timings take the same path to Node-RED and the report writer.

## Try the recording part with the camera off

Run this in Python from the repository root:

```python
from exercise_app.exercises.exercise_set import ExerciseSet

my_set = ExerciseSet("dip")
for right in [160, 85, 155]:
    print(my_set.count_rep_if_complete(None, right))  # False, False, True
print(my_set.to_record(finished=True)["rep_count"])  # 1
```
