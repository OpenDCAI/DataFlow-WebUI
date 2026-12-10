"""Quick demo: run the GEMSVideo agent on a single prompt.

Usage:
    python infer.py --prompt "蓝色泻湖，第一人称视角，斜向拍摄角度，配合空中滑轨的动态运镜"
    python infer.py --prompt-file prompts.txt
"""
import argparse
import os
from pathlib import Path

from agent.GEMS import GEMSVideo

SAVE_DIR = "outputs/demo"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--prompt", default=(
        "蓝色泻湖，第一人称视角，斜向拍摄角度，配合空中滑轨的动态运镜"
    ))
    parser.add_argument("--prompt-file", default=None, help="One prompt per line")
    parser.add_argument("--out", default=None, help="Output .mp4 path (default: outputs/demo/demo.mp4)")
    # Agent overrides (defaults come from .env)
    parser.add_argument("--mllm_url", default=os.getenv("GEMS_MLLM_BASE_URL", ""))
    parser.add_argument("--mllm_model", default=None)
    parser.add_argument("--video_model", default=None)
    parser.add_argument("--resolution", default=None)
    parser.add_argument("--duration", type=int, default=None)
    args = parser.parse_args()

    if args.prompt_file:
        prompt = Path(args.prompt_file).read_text(encoding="utf-8").strip()
    else:
        prompt = args.prompt

    agent = GEMSVideo(video_model=args.video_model, video_resolution=args.resolution,
                      video_duration=args.duration,
                      mllm_url=args.mllm_url, mllm_model=args.mllm_model)

    out_path = Path(args.out) if args.out else Path(SAVE_DIR) / "demo.mp4"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    print(f"Prompt: {prompt}")
    result = agent.run({"prompt": prompt})

    with open(out_path, "wb") as f:
        f.write(result["video_bytes"])
    print(f"\nSaved to: {out_path}")
    print(f"Skill used: {result['skill_id']}")
    print(f"Final prompt: {result['final_prompt']}")


if __name__ == "__main__":
    main()
