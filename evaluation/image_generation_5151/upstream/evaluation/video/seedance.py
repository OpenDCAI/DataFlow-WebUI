"""Generate the raw-prompt Seedance baseline."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'frameworks/GEMS_Video'))
from agent.base_agent import SeedanceVideoClient


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, default=ROOT / 'evaluation/data/video_prompts_200.jsonl')
    parser.add_argument('--out-root', type=Path, default=ROOT / 'outputs/vbench')
    parser.add_argument('--workers', type=int, default=4)
    parser.add_argument('--limit', type=int)
    args = parser.parse_args()
    if args.workers < 1 or (args.limit is not None and args.limit < 1):
        parser.error('--workers and --limit must be positive')
    base, key = os.getenv('SEEDANCE_API_BASE'), os.getenv('SEEDANCE_API_KEY')
    if not base or not key:
        parser.error('set SEEDANCE_API_BASE and SEEDANCE_API_KEY')
    model = os.getenv('SEEDDANCE_MODEL', os.getenv('SEEDANCE_MODEL', 'doubao-seedance-2-5-260628'))
    output = args.out_root / 'seedance'
    output.mkdir(parents=True, exist_ok=True)
    records = [json.loads(line) for line in args.input.read_text(encoding='utf-8').splitlines() if line.strip()]
    records = records[:args.limit]
    identifiers = [row['id'] for row in records]
    if len(set(identifiers)) != len(identifiers) or any(Path(i).name != i or i in {'.','..'} for i in identifiers):
        parser.error('sample IDs must be unique, nonempty filenames')

    def generate(row):
        video = output / (row['id'] + '.mp4')
        if video.is_file() and video.stat().st_size:
            return
        client = SeedanceVideoClient(base, key, model)
        data = client.generate(row['prompt'])
        if not data:
            raise RuntimeError(f"{row['id']}: Seedance returned an empty video")
        partial = video.with_suffix('.part')
        partial.write_bytes(data)
        partial.replace(video)

    with ThreadPoolExecutor(args.workers) as workers:
        list(workers.map(generate, records))
    print(f'{len(records)} videos ready under {output}')


if __name__ == '__main__':
    main()
