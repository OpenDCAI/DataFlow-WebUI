import os
import argparse
from pipeline.core import OneShotPipeline

TEST_PROMPT = "A book floating in the sky, creative and cool concept, make it look artistic and dreamy."

SAVE_DIR = "outputs"

def test_single_pipeline(args):
    pipeline = OneShotPipeline(gen_url=args.gen_url, mllm_url=args.mllm_url,
                               gen_model=args.gen_model, mllm_model=args.mllm_model,
                               gen_api_key=args.gen_api_key, mllm_api_key=args.mllm_api_key,
                               use_skills=not args.no_skills)
    if not os.path.exists(SAVE_DIR):
        os.makedirs(SAVE_DIR, exist_ok=True)
        print(f"Created directory: {SAVE_DIR}")

    print(f"Prompt: {TEST_PROMPT}")

    try:
        image_bytes = pipeline.run({"prompt": TEST_PROMPT})

        save_path = os.path.join(SAVE_DIR, "test_output.png")
        with open(save_path, "wb") as f:
            f.write(image_bytes)

        print(f"Saved to: {save_path}")

    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--gen_url", default=os.getenv("GEMS_IMAGE_BASE_URL", ""))
    parser.add_argument("--mllm_url", default=os.getenv("GEMS_MLLM_BASE_URL", ""))
    parser.add_argument("--gen_model", default=None)
    parser.add_argument("--mllm_model", default=None)
    parser.add_argument("--gen_api_key", default=None)
    parser.add_argument("--mllm_api_key", default=None)
    parser.add_argument("--no_skills", action="store_true",
                        help="Disable skill routing; generate directly from the raw prompt")
    test_single_pipeline(parser.parse_args())
