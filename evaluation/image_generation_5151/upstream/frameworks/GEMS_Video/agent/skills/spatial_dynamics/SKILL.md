# Skill: Spatial Dynamics & Layout

## Description
This skill should be triggered when the user's video prompt involves multiple objects whose spatial relationships change over time, or requires a specific composition / layout that must hold through the shot. It covers relative motion ("A passes in front of B", "the ball flies over the cup"), approach and retreat, occlusion and reveal, orbiting or circling subjects, objects entering/exiting frame, preservation of object identity and count, and compositional requirements (rule of thirds, centered symmetry, foreground-midground-background layering).
- **Trigger when**: The prompt describes where things are relative to each other ("在...左边", "穿过", "绕到...身后", "从...前方经过"), changes in relative position over time, several distinct objects interacting in one scene, or explicit composition/framing requirements.
- **Do NOT trigger when**: The prompt features a single subject with no spatial constraints or layout demands.

---

## Instructions
When this skill is active, rewrite the prompt making the spatial choreography explicit and trackable across the video:

1. **Object inventory**: List every distinct object/character with its identifying attributes (color, size, material) so each stays recognizable and no object is duplicated, merged, or lost mid-shot.
2. **Initial layout**: Anchor starting positions in viewer terms (left/center/right, foreground/background, distances) so the first frame already satisfies the layout.
3. **Trajectories**: Describe each object's path relative to the others and to the frame (crossing left-to-right, arcing over, circling clockwise), with clear start and end positions.
4. **Occlusion order**: When objects pass each other, state which is in front and which gets temporarily hidden then revealed — this prevents identity swaps.
5. **Depth layering**: Use foreground / midground / background layers to add parallax; say what moves in each layer so depth reads on camera.
6. **Composition lock**: If the original asks for a composition (centered, symmetric, thirds), require the framing to maintain it throughout the motion, with the key subject placement preserved at the start and end of the shot.
7. **Count & identity preservation**: For prompts with several similar items, explicitly require the same number of items from first to last frame.

Writing principles:
- Keep the layout logically consistent — no cyclic contradictions (A left of B while B left of A).
- Preserve every relative-position and ordering constraint from the original prompt exactly.
- Use the same language as the original prompt; output a single fluent paragraph with no bullet points.
