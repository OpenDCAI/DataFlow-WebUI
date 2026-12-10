"""Prompt texts shared by the harness pipeline and the reference script."""

# Branch A (image -> text): question-agnostic, so the image is converted to text once
# and the conversion is a reusable modality-conversion step, not a hidden answerer.
DESCRIBE_PROMPT = (
    "You convert an image into text for a reader who cannot see it. Describe the image "
    "exhaustively and objectively: transcribe ALL visible text, labels, numbers, units and "
    "legends; for maps, name every highlighted / colored / outlined region (state, country, "
    "colony, continent, ocean) and where it lies; for diagrams (magnets, food webs, circuits, "
    "Punnett squares, experiments) describe each component, its labels, orientation, distances "
    "and arrows; for tables and charts give the values; for photos, identify the organism, "
    "object or material and its visible traits. Mention colors, positions and counts. "
    "Do not guess at any question; only describe what is in the image."
)

_COMMON_TAIL = (
    "Reason step by step: (1) restate what is asked, (2) list the relevant facts, "
    "(3) evaluate each option, (4) conclude. "
    "You must always commit to exactly one option: if some information is missing, choose the "
    "most plausible option from the text and your background knowledge instead of refusing. "
    "End with a final line of the form 'Answer: X' where X is the option letter."
)

# Branch B / single-modality baseline: text only (question + context + options).
BASELINE_TEMPLATE = (
    "You are answering a multiple-choice science question. The question refers to an image, "
    "but the image is NOT available to you; use only the text below.\n\n"
    "Question: {question}\n"
    "Context: {hint}\n"
    "Options:\n{options}\n\n" + _COMMON_TAIL
)

# Fusion node: the same answerer, same instructions, plus the text converted from the image.
FUSION_TEMPLATE = (
    "You are answering a multiple-choice science question. The question refers to an image; "
    "a detailed textual description of that image (produced by a vision model) is given below. "
    "Fuse the visual evidence with the question and context.\n\n"
    "Image description:\n{image_desc}\n\n"
    "Question: {question}\n"
    "Context: {hint}\n"
    "Options:\n{options}\n\n" + _COMMON_TAIL
)

# Reference only: a VLM that sees the real image directly (not part of the pipeline).
DIRECT_VLM_TEMPLATE = (
    "You are answering a multiple-choice science question about the attached image.\n\n"
    "Question: {question}\n"
    "Context: {hint}\n"
    "Options:\n{options}\n\n" + _COMMON_TAIL
)

# Code string for the harness PandasOperator node that keeps only chains whose final
# answer matches the gold label (rejection sampling -> verified long-chain dataset).
VERIFY_FN = '''def keep_verified(df):
    import re
    def pick(text):
        found = re.findall(r"Answer\\s*[:\\uff1a]\\s*\\**\\s*\\(?([A-E])\\b", str(text or ""))
        return found[-1] if found else None
    df = df.copy()
    df["fusion_pred"] = df["fusion_response"].map(pick)
    return df[df["fusion_pred"] == df["gold"]]
'''
