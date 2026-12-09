# Skill: Camera Language & Cinematography

## Description
This skill should be triggered when the user's video prompt specifies camera behavior: viewpoint, angle, or camera movement. It covers requests mentioning FPV / first-person view, aerial or drone shots, crane shots, dolly / tracking / orbit / push-in / pull-back, handheld, fixed camera, panning and tilting, low/high/oblique angles, close-up or wide lens framing, or multi-viewpoint consistency of the same subject.
- **Trigger when**: The prompt contains terms like "第一人称", "运镜", "滑轨", "航拍", "俯拍", "仰拍", "斜向拍摄", "跟随镜头", "环绕", "推近", "拉远", "固定机位", "FPV", "dolly", "crane", "orbit", "tracking shot", or any explicit instruction about how the camera or viewpoint moves.
- **Do NOT trigger when**: The prompt only describes subject motion and says nothing about the camera or viewpoint.

---

## Instructions
When this skill is active, rewrite the prompt making the camera work explicit, unambiguous, and executable by a text-to-video model in a single continuous shot:

1. **Camera platform**: Name the concrete rig implied by the request (handheld, tripod, Steadicam, drone/FPV, cable cam, crane, dolly on rails) and its stability character (smooth glide vs. subtle shake for realism).
2. **Camera path**: Describe the trajectory in world terms — direction (forward/backward/left/right/up/down), arc or orbit radius, speed profile (constant, accelerating, decelerating), and where the camera ends relative to the subject.
3. **Framing & lens**: Shot size (extreme wide / wide / medium / close-up), lens feel (wide-angle with perspective stretch vs. telephoto compression), and whether the subject stays centered or moves across the frame.
4. **Angle**: Translate oblique/overhead/low angles into concrete height and tilt (e.g. "camera tilted 30 degrees down from above the roofline").
5. **Viewpoint identity**: For first-person or drone views, anchor the camera at eye height / aircraft altitude and describe only what that viewpoint can see; keep parallax consistent with the path.
6. **Subject-camera coordination**: State explicitly how subject motion and camera motion relate (camera leads, follows, counter-moves, or holds while subject exits frame).
7. **Temporal pacing**: Map the camera move onto the shot timeline so the motion completes a readable arc within the video duration.

Writing principles:
- One continuous camera move per shot; avoid cuts, avoid combining contradictory moves (e.g. simultaneous orbit and push-in) unless the original explicitly asks.
- Preserve every camera constraint from the original prompt verbatim in meaning; never soften "第一人称" into a third-person description.
- Use the same language as the original prompt; output a single fluent paragraph with no bullet points.
