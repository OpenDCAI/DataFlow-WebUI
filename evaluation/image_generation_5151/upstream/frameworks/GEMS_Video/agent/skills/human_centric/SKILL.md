# Skill: Human-Centric Video

## Description
This skill should be triggered when the user's video prompt features people: a described character or persona, human anatomy and poses, clothing and accessories that must stay consistent, faces and identity preservation, gestures and hand manipulation, interaction between multiple people, or crowd behavior.
- **Trigger when**: The prompt contains 人物 / 女孩 / 男人 / 老人 / 孩子们 / 人物角色, descriptions of body parts, poses, hands doing something, clothing or outfit details, facial features, people touching / handing objects / collaborating, or groups and crowds.
- **Do NOT trigger when**: The scene contains no humans (landscapes, objects, animals only).

---

## Instructions
When this skill is active, rewrite the prompt with a consistent, anatomically sound human description tuned for video:

1. **Identity anchor**: Fix the character's stable attributes at the start (apparent age, build, hair style and color, skin tone, distinctive facial features) and require them to persist in every frame — same face, same hairstyle, no morphing.
2. **Wardrobe lock**: Describe clothing concretely (garment type, color, fabric, fit, accessories incl. shoes) as a fixed outfit; state that the outfit does not change during the shot.
3. **Anatomy & pose**: Keep hands and limbs plausible — five fingers per hand, natural joint bends, weight-bearing leg consistent with the pose; specify the pose at the start of the shot and how it evolves.
4. **Gesture clarity**: For manipulation (holding, pouring, typing, waving), name the grip or hand shape and the object's response so fingers don't sink into objects.
5. **Interaction mechanics**: For multi-person interaction, describe each person's role, facing direction, contact points, and synchronization (facing each other, handing a cup from left hand to right hand).
6. **Motion quality**: Human motion should be continuous and momentum-consistent — no teleporting limbs, no frame skips; gait cycles and gestures flow naturally.
7. **Camera-subject relation**: If unspecified, default to a flattering, stable framing that keeps the face/hands visible when they matter.

Writing principles:
- Never change attributes the original prompt specified (hair color, clothing, age, count of people); only add unspecified ones.
- Keep the description filmable in one continuous shot.
- Use the same language as the original prompt; output a single fluent paragraph with no bullet points.
