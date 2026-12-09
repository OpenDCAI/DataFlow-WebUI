"""GEMSVideo: single-shot, agent-enhanced text-to-video generation.

Adapted from GEMS (image version). Differences:
  - The generator is the Seedance API (async task + poll + download).
  - NO multi-round verification/refinement loop: the video model is called
    exactly ONCE per prompt. The agent spends its budget BEFORE generation:
      Step 1  plan      — route the prompt to a specialized video skill
      Step 2  decompose — extract every constraint as a checkable requirement
      Step 3  direct    — compose the final video prompt (requirements + skill)
      Step 4  generate  — one Seedance call
"""

import json
import re

from agent.base_agent import BaseAgent

PLANNER_DECISION_PROMPT = (
    "You are a strategic Skill Router for TEXT-TO-VIDEO generation. Your goal is to "
    "determine if the user's video request genuinely requires a specialized skill "
    "or if it can be handled by standard video generation.\n\n"
    "### Available Skills:\n{manifest}\n"
    "### User Request:\n{user_prompt}\n\n"
    "### Evaluation Criteria:\n"
    "1. **Relevance**: Does the request explicitly match the 'DESCRIPTION' of a skill?\n"
    "2. **Added Value**: Does using this skill provide significant benefits (e.g. specific camera "
    "work, physical causality, spatial choreography, human consistency, environment realism) that "
    "standard generation lacks?\n"
    "3. **Default to NONE**: If the request is simple, generic, or does not strongly align with "
    "any skill, you MUST choose 'NONE'.\n\n"
    "### Response Requirement:\n"
    "- If a skill is a strong match, respond ONLY with the SKILL_ID.\n"
    "- Otherwise, respond ONLY with 'NONE'.\n"
    "Do not provide any explanation, preamble, or punctuation."
)

DECOMPOSE_PROMPT = (
    "Analyze the user's text-to-video prompt. "
    "Break it down into specific, individually checkable requirements for the resulting video. "
    "Cover subject identity and appearance, actions and motion, camera/viewpoint behavior, "
    "spatial layout, physical causality and event order, style and atmosphere. "
    "Each requirement must be a short statement that could later be verified with a simple "
    "'yes' or 'no' by watching the video. "
    "Do not add requirements the user did not ask for. "
    "YOU MUST RESPOND ONLY WITH A JSON ARRAY OF STRINGS. "
    "Example format: [\"The video shows a red ball\", \"The ball rolls from left to right\", "
    "\"The camera is fixed\", \"The scene is a wooden table indoors\"]"
)

DIRECTOR_PROMPT_TEMPLATE = (
    "You are an expert video director writing the FINAL generation prompt for a "
    "text-to-video model.\n\n"
    "### Original User Prompt:\n{original_prompt}\n\n"
    "### Requirements checklist (EVERY item must be satisfied by the final video):\n"
    "{requirements}\n\n"
    "{skill_section}"
    "### Task:\n"
    "Rewrite the prompt into ONE rich, concrete paragraph describing a {duration}-second "
    "{resolution} {ratio} video.\n"
    "1. Preserve EVERY requirement on the checklist exactly — never drop, weaken, "
    "contradict, or re-interpret any of them.\n"
    "2. Write the final prompt in the SAME language as the original user prompt.\n"
    "3. Only add details the original left unspecified: subject appearance, motion "
    "trajectory and pacing across the shot, camera language (movement, angle, lens), "
    "lighting and atmosphere, visual style and level of realism.\n"
    "4. Describe a SINGLE continuous shot with clear temporal progression "
    "(opening state -> development -> ending state) that fits {duration} seconds; "
    "no scene cuts, no montage.\n"
    "5. Do not request on-screen text, subtitles, watermarks, split screens, or collages.\n"
    "Return ONLY the final prompt text — no preamble, no quotes, no bullet lists."
)


class GEMSVideo(BaseAgent):
    """Agent that enhances a video prompt, then generates the video exactly once."""

    def plan(self, original_prompt: str):
        """Route to a skill. Returns (skill_id, skill_instructions)."""
        manifest = self.skill_manager.get_skill_manifest()

        decision_task = PLANNER_DECISION_PROMPT.format(
            manifest=manifest,
            user_prompt=original_prompt
        )
        decision = self.think(decision_task).strip()

        # Router may wrap the id in quotes/markdown fences; take the last word
        # and match against known skills.
        candidates = re.findall(r"[A-Za-z0-9_\-]+", decision)
        skill_id = next((c for c in reversed(candidates)
                         if c in self.skill_manager.skills), None)

        if skill_id:
            print(f"🎯 Skill triggered: {skill_id}")
            return skill_id, self.skill_manager.skills[skill_id]["instructions"]

        print("⏭️ No skill triggered.")
        return None, ""

    def decompose(self, prompt: str) -> list:
        """Extract the original prompt's constraints as a requirements checklist."""
        task = f"{DECOMPOSE_PROMPT}\n\nUser Prompt: {prompt}"
        response = self.think(task).strip()

        try:
            match = re.search(r'\[.*\]', response, re.DOTALL)
            if match:
                questions = json.loads(match.group())
            else:
                questions = json.loads(response)

            if isinstance(questions, list):
                return [q for q in questions if isinstance(q, str) and q.strip()]
            return []

        except (json.JSONDecodeError, Exception) as e:
            print(f"[Error] JSON parsing failed, returning raw line-split results. Error: {e}")
            return [line.strip() for line in response.split('\n') if line.strip()]

    def direct(self, original_prompt: str, requirements: list,
               skill_instructions: str) -> str:
        """Compose the final video prompt (skill-aware director pass)."""
        if skill_instructions:
            skill_section = (
                "### Selected Skill Instructions (follow these when composing):\n"
                f"{skill_instructions}\n\n"
            )
        else:
            skill_section = ""

        task = DIRECTOR_PROMPT_TEMPLATE.format(
            original_prompt=original_prompt,
            requirements="\n".join(f"- {r}" for r in requirements) or "- (none)",
            skill_section=skill_section,
            duration=self.video_client.metadata["duration"],
            resolution=self.video_client.metadata["resolution"],
            ratio=self.video_client.metadata["ratio"],
        )
        final_prompt = self.think(task).strip()

        # Strip markdown fences / 'Final prompt:' style prefixes if present.
        final_prompt = re.sub(r"^```[a-zA-Z]*\n?|```$", "", final_prompt).strip()
        final_prompt = re.sub(r"^(final|enhanced|video)\s*prompt\s*[:：]\s*",
                              "", final_prompt, flags=re.IGNORECASE).strip()
        return final_prompt

    def run(self, item: dict) -> dict:
        """Enhance then generate ONCE. Returns video bytes plus a run log."""
        original_prompt = item.get("prompt", "")

        print(f"\n[Step 1] Skill routing and planning...")
        skill_id, skill_instructions = self.plan(original_prompt)

        print(f"\n[Step 2] Decomposing requirements...")
        requirements = self.decompose(original_prompt)
        if not requirements:
            requirements = [original_prompt]
        for r in requirements:
            print(f"  • {r}")

        print(f"\n[Step 3] Directing: composing the final video prompt...")
        final_prompt = self.direct(original_prompt, requirements, skill_instructions)
        print(f"🎬 Final prompt: {final_prompt}")

        print(f"\n[Step 4] Generating video (single chance)...")
        video_bytes = self.generate(final_prompt)
        print(f"✅ Video generated ({len(video_bytes) / 1e6:.1f} MB)")

        return {
            "video_bytes": video_bytes,
            "original_prompt": original_prompt,
            "final_prompt": final_prompt,
            "skill_id": skill_id,
            "requirements": requirements,
        }
