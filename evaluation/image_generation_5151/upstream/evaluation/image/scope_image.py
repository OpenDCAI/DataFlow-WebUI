"""Batch image generation using the single-shot SCOPE workflow."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
FRAMEWORK = ROOT / 'frameworks/SCOPE_Image'
DEFAULT_INPUT = {
    'qwen-image-bench': ROOT / 'evaluation/data/qwen_image_bench_hf_v0518.jsonl',
    'longtextbench': ROOT / 'evaluation/data/text_prompts_zh.jsonl',
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--benchmark', choices=DEFAULT_INPUT, required=True)
    parser.add_argument('--input', type=Path)
    parser.add_argument('--out-root', type=Path, default=ROOT / 'outputs')
    parser.add_argument('--run-name', default='scope_image')
    parser.add_argument('--workers', type=int, default=1)
    parser.add_argument('--limit', type=int)
    parser.add_argument('--repeats', type=int, default=4, help='Repeats per LongText-Bench prompt')
    parser.add_argument('--codex-model')
    parser.add_argument('--codex-provider')
    parser.add_argument('--codex-sandbox')
    args = parser.parse_args()
    if min(args.workers, args.repeats) < 1 or (args.limit is not None and args.limit < 1):
        parser.error('--workers, --repeats, and --limit must be positive')

    image_bench = args.benchmark == 'qwen-image-bench'
    records = [json.loads(line) for line in (args.input or DEFAULT_INPUT[args.benchmark]).read_text(encoding='utf-8').splitlines() if line.strip()]
    tasks = [(row, repeat) for row in records[:args.limit] for repeat in range(1, (1 if image_bench else args.repeats)+1)]
    folder = (args.out_root / args.benchmark).resolve()
    images = folder / 'images' / args.run_name
    images.mkdir(parents=True, exist_ok=True)
    cases = folder / 'runs' / args.run_name
    flag_values = (('--codex-model',args.codex_model), ('--codex-provider',args.codex_provider), ('--codex-sandbox',args.codex_sandbox))

    def generate(task):
        row, repeat = task
        prompt = row['prompt_cn' if image_bench else 'prompt']
        ident = int(row['ID' if image_bench else 'prompt_id'])
        key = f'{ident:06d}' if image_bench else f'{ident:04d}_{repeat}'
        dest = images / f'{key}.png'
        if not dest.is_file() or not dest.stat().st_size:
            case = cases / key
            case.mkdir(parents=True, exist_ok=True)
            input_file = case / 'benchmark_prompt.txt'
            input_file.write_text(prompt, encoding='utf-8')
            command = [sys.executable, str(FRAMEWORK / 'infer.py'), '--prompt-file', str(input_file), '--output-dir', str(case)]
            for flag, value in flag_values:
                if value:
                    command.extend((flag,value))
            subprocess.run(command, check=True)
            state = json.loads((case/'metrics.json').read_text(encoding='utf-8'))
            output = Path(state['image_path'])
            if not output.is_absolute():
                output = FRAMEWORK / output
            if output.suffix.lower() != '.png':
                from PIL import Image
                with Image.open(output) as frame:
                    frame.save(dest.with_suffix('.part'), format='PNG')
            else:
                shutil.copyfile(output, dest.with_suffix('.part'))
            dest.with_suffix('.part').replace(dest)
        if image_bench:
            return {'ID':ident,'prompt':prompt,'image_path':str(dest)}
        return {'prompt_id':ident,'repeat':repeat,'prompt':prompt,'text':row['text'],'image_path':str(dest)}

    with ThreadPoolExecutor(args.workers) as workers:
        completed = list(workers.map(generate,tasks))
    manifest = folder/f'{args.run_name}.jsonl'
    by_image = {}
    if manifest.is_file():
        by_image.update((row['image_path'],row) for row in map(json.loads,manifest.read_text(encoding='utf-8').splitlines()) if Path(row['image_path']).is_file())
    by_image.update((row['image_path'],row) for row in completed)
    partial = manifest.with_suffix('.part')
    with partial.open('w', encoding='utf-8') as handle:
        for key in sorted(by_image):
            handle.write(json.dumps(by_image[key],ensure_ascii=False)+'\n')
    partial.replace(manifest)
    print(f'{len(completed)} images ready. Manifest: {manifest}')


if __name__ == '__main__':
    main()
