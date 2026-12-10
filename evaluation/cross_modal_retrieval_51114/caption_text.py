"""Post-processing of VideoCaptionGenerator replies for round 2 (shared by run_captions.py / run_eval_r2.py).

gpt-5.4-mini on the gateway sometimes leaks its code-interpreter transcript (e.g. ``from PIL import
Image ... [((320, 240), 'RGB')]``) in front of the actual sentences.  ``caption_sentences`` keeps
only the descriptive sentences: if code markers are present, everything up to the last ``]`` / ``>>``
is dropped; then lines containing code characters are removed.  The rule is fixed and applied
identically to val and test.
"""
import re

CODE_MARKERS = re.compile(r"import |Image\.open|<<ImageDisplayed>>|/mnt/data/|plt\.")
CODE_CHARS = re.compile(r"[=\[\]{}<>()`#]")
# replies meaning the frames did not arrive (gateway dropped the images)
NO_FRAMES = re.compile(r"NO_FRAMES|can.?t see|cannot see|unable to see|no (frames|images)|"
                       r"don.?t see any|not able to view|no visible|haven.?t (been )?(provided|shared)|"
                       r"please (upload|provide|share)", re.I)


def caption_sentences(text):
    text = text or ""
    if CODE_MARKERS.search(text):
        ends = [text.rfind("]") + 1 if "]" in text else -1, text.rfind(">>") + 2 if ">>" in text else -1]
        cut = max(ends)
        text = text[cut:] if cut >= 0 else text
    out = []
    for line in text.splitlines():
        line = line.strip(" -*\t")
        if line and not CODE_CHARS.search(line) and not CODE_MARKERS.search(line) and re.search(r"[A-Za-z]", line):
            out.append(line)
    return out


def is_bad(text):
    """True when the reply must be re-requested: empty, 'cannot see frames', or no usable sentence."""
    return not text or bool(NO_FRAMES.search(text)) or len(caption_sentences(text)) < 2


def has_code_leak(text):
    return bool(CODE_MARKERS.search(text or ""))
