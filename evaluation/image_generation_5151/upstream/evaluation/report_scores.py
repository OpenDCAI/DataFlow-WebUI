"""Aggregate the four-metric video score and the image perception–OCR score."""
import argparse
from collections import defaultdict
import json
from math import isfinite
from pathlib import Path
from statistics import mean

VIDEO = ('subject_consistency', 'background_consistency', 'motion_smoothness', 'imaging_quality')
IMAGE = ('Quality', 'Aesthetics', 'Alignment', 'Real-world Fidelity', 'Creative Generation')


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def jsonl(path):
    with path.open(encoding='utf-8') as handle:
        return [json.loads(line) for line in handle if line.strip()]


def video(prompts, scores, score_root):
    prompt_rows = jsonl(prompts)
    categories = {row['id']: row['category'] for row in prompt_rows}
    if not categories or len(categories) != len(prompt_rows):
        raise ValueError('prompt IDs must be nonempty and unique')
    if scores:
        rows = jsonl(scores)
    else:
        rows = [
            {'id': row['video_id'], 'model': row['model_name'], **{metric:row[metric] for metric in VIDEO}}
            for path in sorted(score_root.glob('*/*.json'))
            if path.name not in {'aggregate.json','summary.json'}
            for row in [load(path)]
        ]
    paired = defaultdict(dict)
    for row in rows:
        ident, model = row['id'], row['model']
        if ident not in categories or ident in paired[model]:
            raise ValueError(f'{model}: unexpected or duplicate sample {ident}')
        vector = {key:row[key] for key in VIDEO}
        if any(not isinstance(x,(float,int)) or not isfinite(x) or not 0 <= x <= 1 for x in vector.values()):
            raise ValueError(f'{model}/{ident}: every metric must be in [0, 1]')
        paired[model][ident] = {**vector,'score':mean(vector.values())}
    if not paired:
        raise ValueError('no videos scored')
    results = {}
    for model, samples in paired.items():
        missing = set(categories) - samples.keys()
        if missing:
            raise ValueError(f'{model}: missing {len(missing)} prompt IDs')
        groups = defaultdict(list)
        for ident, result in samples.items():
            groups[categories[ident]].append(result['score'])
        results[model] = {
            'n':len(samples),
            **{metric:mean(r[metric] for r in samples.values()) for metric in (*VIDEO,'score')},
            'categories':{k:{'n':len(v),'score':mean(v)} for k,v in sorted(groups.items())}
        }
    return results


def image(qwen, ocr):
    dimensions=load(qwen)['level1']
    rows=jsonl(ocr)
    matched = sum(r['matched_characters'] if 'matched_characters' in r else r['match_word_count'] for r in rows)
    total = sum(r['target_characters'] if 'target_characters' in r else r['gt_word_count'] for r in rows)
    if not total or not 0 <= matched <= total:
        raise ValueError('OCR requires valid nonempty character counts')
    perception = mean(dimensions[key] for key in IMAGE)/100
    ocr_score = matched / total
    return {'perception':perception,'ocr':ocr_score,'overall':mean((perception,ocr_score)),'ocr_images':len(rows)}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    modes=parser.add_subparsers(dest='mode',required=True)
    v=modes.add_parser('video')
    v.add_argument('--prompts',type=Path,required=True)
    source=v.add_mutually_exclusive_group(required=True)
    source.add_argument('--scores',type=Path,help='Released video/scores.jsonl')
    source.add_argument('--score-root',type=Path,help='Directory of Sci-VBench per-model folders')
    i=modes.add_parser('image')
    i.add_argument('--qwen-scores',type=Path,required=True)
    i.add_argument('--ocr',type=Path,required=True)
    args=parser.parse_args()
    computed = video(args.prompts,args.scores,args.score_root) if args.mode=='video' else image(args.qwen_scores,args.ocr)
    print(json.dumps(computed, indent=2, ensure_ascii=False, allow_nan=False))


if __name__=='__main__':
    main()
