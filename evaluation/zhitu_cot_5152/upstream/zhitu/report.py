"""Require full coverage and calculate equal-weight benchmark/group means."""
import argparse
import collections
from pathlib import Path
from .io import rows, write_json
from .protocol import ORDER, REAL, ANALYTICAL


def summarize(records, questions):
    assert len(records) == len({r['id'] for r in records}) == len(questions) == 22964
    assert {r['id'] for r in records} == {q['id'] for q in questions}
    assert len({(r['label'], r['language'], r['model']) for r in records}) == 1
    counts = collections.Counter(q['source'] for q in questions)
    table = []
    for source in ORDER:
        selected = [r for r in records if r['source'] == source]
        assert len(selected) == counts[source]
        units = collections.defaultdict(list)
        for row in selected:
            units[row['unit_id']].append(row['correct'])
        table.append({'benchmark': source, 'accuracy': 100 * sum(r['correct'] for r in selected) / len(selected),
            'rows': len(selected), 'coverage': 1.,
            'mean_output_tokens': sum(r['output_tokens'] for r in selected) / len(selected),
            'length_limited_percent': 100 * sum(r['finish_reason'] == 'length' for r in selected) / len(selected),
            'cycle_accuracy': 100 * sum(all(values) for values in units.values()) / len(units)})
    scores = {r['benchmark']: r['accuracy'] for r in table}
    means = {name: sum(scores[b] for b in group) / len(group)
             for name, group in [('real_world_6', REAL), ('analytical_9', ANALYTICAL), ('all_15', ORDER)]}
    return {'label': records[0]['label'], 'language': records[0]['language'], 'model': records[0]['model'],
            'table': table, 'means': means, 'rows': len(records), 'coverage': 1.,
            'judge_length_limited': sum(r.get('judge_finish_reason') == 'length' for r in records)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--scores', type=Path, nargs='+', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    questions = [q for q in rows(args.root / 'benchmarks/mvr15/inputs/questions.jsonl.gz') if q['source'] in ORDER]
    records = [r for path in args.scores for r in rows(path)]
    result = summarize(records, questions)
    write_json(args.output, result)
    print(result['means'])


if __name__ == '__main__':
    main()
