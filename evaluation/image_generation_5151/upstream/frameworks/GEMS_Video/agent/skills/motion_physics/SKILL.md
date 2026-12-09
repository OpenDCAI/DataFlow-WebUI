# Skill: Motion Physics & Natural Phenomena

## Description
This skill should be triggered when the user's video prompt involves physical dynamics, mechanics, thermodynamics, or ordered multi-step motion that must obey real-world causality. It covers collisions, falling and projectile motion, floating and buoyancy, fluid flow, splashes and waves, wind and smoke, melting / freezing / boiling / evaporation, burning, sparks and fire, electricity, elastic deformation, friction, gears and machinery, as well as explicit action sequences ("first A, then B, finally C").
- **Trigger when**: The prompt contains physical phenomena ("碰撞", "下落", "融化", "沸腾", "燃烧", "冒烟", "飞溅", "流动", "风吹", "反弹", "旋转齿轮"), scientific or mechanical processes, or temporal ordering words ("先...再...最后...", "先...然后...") describing a sequence of actions or state changes.
- **Do NOT trigger when**: The prompt only asks for ambient scene motion (drifting clouds, gentle sway) with no specific physical interaction or ordering to get right.

---

## Instructions
When this skill is active, rewrite the prompt so every physical event is concrete, causal, and temporally well-posed for a short single-shot video:

1. **Material & medium**: Give each interacting object a material (wood, metal, glass, water, ice, cloth...) so its physical response is implied; name the medium (air, water, vacuum) when it matters.
2. **Causality chain**: Order events as cause → effect with realistic delays (a struck ball accelerates before it travels; heat applied before smoke rises). Never let effects precede causes.
3. **Correct dynamics**: Match motion to physics — gravity acceleration, parabolic trajectories, momentum conservation in collisions, splash height vs. impact speed, buoyancy vs. density, melting that starts at the heat source and progresses outward.
4. **State transitions**: For phase changes (melt/freeze/boil/burn), describe the intermediate visual states in order (ice glistens → edges bead with water → shape slumps → puddle forms) so the model renders progression, not a jump cut between states.
5. **Sequential actions**: For "first A then B finally C" prompts, lay the steps along the shot timeline with approximate beats (e.g. "in the first second... over the next two seconds... as the shot ends...") and keep the same subject, scene, and lighting across steps.
6. **Scale & speed**: Keep speeds, sizes, and forces plausible for the scene scale; slow-motion only if requested.

Writing principles:
- Preserve every physical constraint and the exact order of steps from the original prompt; do not add or remove steps.
- Prefer observable visual descriptions over abstract physics vocabulary the video model may not ground.
- Use the same language as the original prompt; output a single fluent paragraph with no bullet points.
