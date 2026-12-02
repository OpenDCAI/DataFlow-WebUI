"""Check that the fast-tokenizer path in embed_server.py matches SiglipTokenizer (sentencepiece).

Run with a Python that has sentencepiece (e.g. /usr/bin/python3): python siglip_tok_check.py <model_dir> <captions.txt>
"""
import re
import string
import sys

from transformers import PreTrainedTokenizerFast, SiglipTokenizer

model_dir, caps = sys.argv[1], [l.rstrip("\n") for l in open(sys.argv[2], encoding="utf-8") if l.strip()]
ref = SiglipTokenizer.from_pretrained(model_dir)
fast = PreTrainedTokenizerFast(tokenizer_file=f"{model_dir}/tokenizer.json")


def canon(t):
    t = t.lower().translate(str.maketrans("", "", string.punctuation))
    return re.sub(r"\s+", " ", t).strip()


bad = 0
for c in caps:
    a = ref(c, padding="max_length", truncation=True, max_length=64)["input_ids"]
    b = fast(canon(c), padding="max_length", truncation=True, max_length=64)["input_ids"] if fast.pad_token else None
    if b is None:
        b = fast(canon(c), truncation=True, max_length=64)["input_ids"]
        b = b + [1] * (64 - len(b))
    if a != b:
        bad += 1
        if bad <= 3:
            print("MISMATCH", repr(c), a[:20], b[:20])
print(f"{len(caps) - bad}/{len(caps)} identical")
