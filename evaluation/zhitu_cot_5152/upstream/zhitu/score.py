"""Score the full selected candidate file with strict GUI geometry and Compass final answers."""
import argparse
import json
from pathlib import Path
from .io import rows, write_json
from .protocol import ORDER, project
from .point_protocol import parse_point, geometry
from .compass_parser import process_judgment
from .compass_prompt import CV_PROMPT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--predictions', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--judge', default='opencompass/CompassVerifier-7B')
    args = parser.parse_args()
    questions = {q['id']: q for q in rows(args.root / 'benchmarks/mvr15/inputs/questions.jsonl.gz') if q['source'] in ORDER}
    predictions = list(rows(args.predictions))
    assert len(predictions) == len({p['id'] for p in predictions}), 'Merge only shards from one model/language.'
    assert len({(p['label'], p['language'], p['model']) for p in predictions}) == 1
    assert {p['id'] for p in predictions} <= questions.keys()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    existing = list(rows(args.output)) if args.output.exists() else []
    done = {r['id'] for r in existing}
    assert len(done) == len(existing) and done <= {p['id'] for p in predictions}
    identity = (predictions[0]['label'], predictions[0]['language'], predictions[0]['model'])
    assert all((r['label'], r['language'], r['model']) == identity for r in existing), 'Existing scores belong to another run.'
    queue, immediate = [], []
    for prediction in predictions:
        if prediction['id'] in done:
            continue
        q = questions[prediction['id']]
        final, valid = project(prediction['response'])
        record = {k: prediction[k] for k in ['id', 'source', 'unit_id', 'group_id', 'label',
                  'language', 'model', 'output_tokens', 'finish_reason']}
        record.update(final=final, valid_final=valid)
        if q['source'] == 'OSWorld_G':
            point = parse_point(final)
            record.update(point=point, correct=bool(valid and point is not None and
                geometry(point, q['metadata']['target_region'], q['image_sizes'][0])), judge='geometry')
            immediate.append(record)
        elif not valid:
            record.update(correct=False, verdict=None, judge='no_valid_final')
            immediate.append(record)
        else:
            queue.append((q, record))
    with args.output.open('a', encoding='utf-8', buffering=1) as out:
        for record in immediate:
            out.write(json.dumps(record, ensure_ascii=False) + '\n')
        if queue:
            from vllm import LLM, SamplingParams
            llm = LLM(model=args.judge, dtype='bfloat16', tensor_parallel_size=1,
                max_model_len=32768, gpu_memory_utilization=.60, enforce_eager=True,
                max_num_seqs=16, max_num_batched_tokens=8192, async_scheduling=False,
                enable_prefix_caching=False, seed=42)
            tok = llm.get_tokenizer()
            sampling = SamplingParams(temperature=0, top_p=1, top_k=-1,
                                      repetition_penalty=1., max_tokens=2048, seed=42)
            for start in range(0, len(queue), 8):
                batch = queue[start:start + 8]
                prompts = []
                for q, record in batch:
                    prompt = CV_PROMPT.format(question=q['judge_question'],
                        gold_answer=q['reference_plan']['canonical'], llm_response=record['final'])
                    ids = tok.apply_chat_template([{'role': 'user', 'content': prompt}],
                                                  tokenize=True, add_generation_prompt=True)
                    assert len(ids) + 2048 <= 32768, 'Judge context overflow; do not silently truncate.'
                    prompts.append({'prompt_token_ids': ids})
                results = llm.generate(prompts, sampling, use_tqdm=False)
                assert len(results) == len(batch)
                for (_, record), result in zip(batch, results):
                    answer = result.outputs[0]
                    verdict = process_judgment(answer.text)
                    record.update(correct=verdict == 'A', verdict=verdict or None,
                        judgment=answer.text, judge=args.judge, judge_finish_reason=answer.finish_reason,
                        judge_output_tokens=len(answer.token_ids))
                    out.write(json.dumps(record, ensure_ascii=False) + '\n')
    scored = list(rows(args.output))
    assert len(scored) == len({r['id'] for r in scored}) == len(predictions)
    write_json(args.output.with_suffix('.complete.json'), {'passed': True, 'scored': len(scored),
        'judge_length_limited': sum(r.get('judge_finish_reason') == 'length' for r in scored)})


if __name__ == '__main__':
    main()
