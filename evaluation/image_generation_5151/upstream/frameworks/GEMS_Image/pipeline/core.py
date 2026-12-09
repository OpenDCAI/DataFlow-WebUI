import base64
import os

import requests
from openai import OpenAI

from pipeline.skill_manager import SkillManager

PLANNER_DECISION_PROMPT = (
    "You are a strategic Skill Router. Your goal is to determine if the user's request "
    "genuinely requires a specialized skill or if it can be handled by standard generation.\n\n"
    "### Available Skills:\n{manifest}\n"
    "### User Request:\n{user_prompt}\n\n"
    "### Evaluation Criteria:\n"
    "1. **Relevance**: Does the request explicitly match the 'DESCRIPTION' of a skill?\n"
    "2. **Added Value**: Does using this skill provide significant benefits (e.g., specific artistic styles, "
    "complex logic, or reference handling) that standard generation lacks?\n"
    "3. **Default to NONE**: If the request is simple, generic, or does not strongly align with any skill, "
    "you MUST choose 'NONE'.\n\n"
    "### Response Requirement:\n"
    "- If a skill is a strong match, respond ONLY with the SKILL_ID.\n"
    "- Otherwise, respond ONLY with 'NONE'.\n"
    "Do not provide any explanation, preamble, or punctuation."
)

SKILL_ENHANCE_TEMPLATE = (
    "Based on the following skill instructions, enhance the user's prompt.\n"
    "### Skill Instructions:\n{instructions}\n\n"
    "### Original Prompt: {prompt}\n\n"
    "Return ONLY the final enhanced prompt text."
)


class OneShotPipeline:
    """One-shot generation pipeline: skill routing -> prompt enhancement -> single generation.

    Unlike the GEMS agent there is no decompose/verify/refine loop: each prompt
    produces exactly one image.
    """

    def __init__(self, gen_url=None, mllm_url=None,
                 gen_model=None, mllm_model=None,
                 gen_api_key=None, mllm_api_key=None,
                 use_skills=True):
        gen_url = gen_url or os.getenv("GEMS_IMAGE_BASE_URL", "")
        mllm_url = mllm_url or os.getenv("GEMS_MLLM_BASE_URL", "")
        self.gen_url = gen_url
        self.mllm_url = mllm_url
        self.gen_model = gen_model or os.getenv("GEMS_IMAGE_MODEL", "gpt-image-1k")
        self.mllm_model = mllm_model or os.getenv("GEMS_MLLM_MODEL", "gpt-5.6-sol")
        self.gen_api_key = gen_api_key or os.getenv("GEMS_IMAGE_API_KEY", "none")
        self.mllm_api_key = mllm_api_key or os.getenv("GEMS_MLLM_API_KEY", "none")
        if use_skills and not mllm_url:
            raise ValueError("mllm_url is required when skill routing is enabled")
        self.client = OpenAI(api_key=self.mllm_api_key, base_url=mllm_url) if use_skills else None
        self.image_client = None
        # A local FastAPI server uses /generate; cloud providers expose /v1.
        if gen_url and not gen_url.rstrip("/").endswith("/generate"):
            self.image_client = OpenAI(api_key=self.gen_api_key, base_url=gen_url)
        self.skill_manager = SkillManager()
        self.use_skills = use_skills

    def generate(self, prompt: str) -> bytes:
        if self.image_client is not None:
            result = self.image_client.images.generate(
                model=self.gen_model, prompt=prompt, size="1024x1024", n=1
            )
            item = result.data[0]
            if getattr(item, "url", None):
                resp = requests.get(item.url, timeout=600)
                resp.raise_for_status()
                return resp.content
            if getattr(item, "b64_json", None):
                return base64.b64decode(item.b64_json)
            raise Exception("Image API returned neither url nor b64_json")
        if not self.gen_url:
            raise ValueError("gen_url is required")
        params = {"prompt": prompt}
        response = requests.post(self.gen_url, params=params, timeout=600)
        if response.status_code == 200:
            return response.content
        else:
            raise Exception(f"API Error: {response.status_code} - {response.text}")

    def think(self, prompt: str, images: list = None) -> str:
        if images is None:
            images = []

        segments = prompt.split("<image>")
        content = []

        for i in range(len(segments)):
            if segments[i]:
                content.append({"type": "text", "text": segments[i]})

            if i < len(images):
                base64_image = base64.b64encode(images[i]).decode('utf-8')
                content.append({
                    "type": "image_url",
                    "image_url": {
                        "url": f"data:image/png;base64,{base64_image}"
                    }
                })

        try:
            response = self.client.chat.completions.create(
                model=self.mllm_model,
                messages=[{"role": "user", "content": content}],
                max_tokens=16384,
            )
            return response.choices[0].message.content
        except Exception as e:
            raise Exception(f"MLLM : {e}")

    def plan(self, original_prompt: str) -> str:
        """Optionally route to a skill and rewrite the prompt.

        Falls back to the original prompt when skills are disabled or the
        routing/enhancement call fails, so a single generation never aborts
        on the MLLM side.
        """
        if not self.use_skills:
            return original_prompt
        try:
            manifest = self.skill_manager.get_skill_manifest()
            decision_task = PLANNER_DECISION_PROMPT.format(
                manifest=manifest,
                user_prompt=original_prompt
            )
            skill_id = self.think(decision_task).strip()

            if skill_id not in self.skill_manager.skills:
                print("⏭️ No skill triggered, using original prompt.")
                return original_prompt

            print(f"🎯 LLM decided to trigger skill: {skill_id}")
            skill_info = self.skill_manager.skills[skill_id]
            enhance_task = SKILL_ENHANCE_TEMPLATE.format(
                instructions=skill_info['instructions'],
                prompt=original_prompt
            )
            enhanced_prompt = self.think(enhance_task).strip()
            print(f"🚀 Enhanced Prompt: {enhanced_prompt}")
            return enhanced_prompt
        except Exception as e:
            print(f"[Warning] Skill planning failed, falling back to original prompt: {e}")
            return original_prompt

    def run(self, item: dict) -> bytes:
        prompt = self.plan(item.get("prompt", ""))
        return self.generate(prompt)
