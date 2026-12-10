"""Frozen benchmark membership and final-answer projection used by this release."""
import re

ORDER = ['OSWorld_G', 'CV-Bench-2D', 'CV-Bench-3D', 'MMBench_DEV_EN_V11',
         'RealWorldQA', 'CountBenchQA', 'SFE', 'MMMU_DEV_VAL', 'ScienceQA_TEST',
         'MathVista_MINI', 'MathVerse_MINI', 'LogicVista', 'VisuLogic',
         'ChartQA_TEST', 'CharXiv_reasoning_val']
REAL = ORDER[:6]
ANALYTICAL = ORDER[6:]
GENERATION = dict(temperature=0, top_p=1, top_k=-1, repetition_penalty=1.05,
                  max_tokens=16384, stop_token_ids=[248044, 248046], seed=42)
IMAGE_PROCESSING = dict(min_pixels=65536, max_pixels=16777216)


def project(text, prefix='think'):
    if prefix == 'think' and '</think>' not in text:
        return '', False
    if '<think>' in text and '</think>' not in text:
        return '', False
    value = text.rsplit('</think>', 1)[-1].strip()
    tags = list(re.finditer(r'<answer>\s*([\s\S]*?)\s*</answer>', value, re.I))
    if re.search(r'<answer>', value, re.I):
        if not tags or re.search(r'<answer>', value[tags[-1].end():], re.I):
            return '', False
        value = tags[-1].group(1).strip()
    return value, bool(value)
