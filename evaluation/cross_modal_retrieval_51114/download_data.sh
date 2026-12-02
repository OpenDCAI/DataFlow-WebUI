#!/usr/bin/env bash
# Download the test data + SigLIP weights for the 5.1.1.1.4 retrieval evaluation (~7.7 GB download).
# Usage: bash download_data.sh [DATA_ROOT=/data/hrm/eval-data/cross_modal_retrieval_51114]
set -euo pipefail
ROOT=${1:-/data/hrm/eval-data/cross_modal_retrieval_51114}
HF=${HF_ENDPOINT:-https://hf-mirror.com}
mkdir -p "$ROOT"/{flickr30k,msrvtt,msvd,models/siglip-so400m-patch14-384}
get() { [ -s "$2" ] || curl -fsSL -o "$2" "$1"; }

# Flickr30K 1K test (Karpathy split): 1000 images x 5 captions (~140 MB)
D=$HF/datasets/nlphuji/flickr_1k_test_image_text_retrieval/resolve/main
get $D/test_1k_flickr.csv "$ROOT/flickr30k/test_1k_flickr.csv"
get $D/images_flickr_1k_test.zip "$ROOT/flickr30k/images.zip"
[ -d "$ROOT/flickr30k/images" ] || unzip -q "$ROOT/flickr30k/images.zip" -d "$ROOT/flickr30k/images"

# MSR-VTT: 1K-A test list (JSFusion) + all 20 captions/video + videos (~2.2 GB zip, 10k clips)
D=$HF/datasets/friedrichor/MSR-VTT/resolve/main
get $D/msrvtt_test_1k.json "$ROOT/msrvtt/msrvtt_test_1k.json"
get $D/raw_data/MSRVTT_data.json "$ROOT/msrvtt/MSRVTT_data.json"
get $D/MSRVTT_Videos.zip "$ROOT/msrvtt/MSRVTT_Videos.zip"
[ -d "$ROOT/msrvtt/video" ] || (cd "$ROOT/msrvtt" && unzip -q MSRVTT_Videos.zip)   # -> msrvtt/video/*.mp4

# MSVD: test split (670 videos, all reference captions) + videos (~1.8 GB zip)
D=$HF/datasets/friedrichor/MSVD/resolve/main
get $D/msvd_test.json "$ROOT/msvd/msvd_test.json"
get $D/MSVD_Videos.zip "$ROOT/msvd/MSVD_Videos.zip"
[ -d "$ROOT/msvd/YouTubeClips" ] || (cd "$ROOT/msvd" && unzip -q MSVD_Videos.zip)  # -> msvd/YouTubeClips/*.avi

# SigLIP so400m/14 @384 (Apache-2.0, ~3.5 GB)
M=$HF/google/siglip-so400m-patch14-384/resolve/main
for f in config.json preprocessor_config.json special_tokens_map.json spiece.model tokenizer.json \
         tokenizer_config.json model.safetensors; do
  get $M/$f "$ROOT/models/siglip-so400m-patch14-384/$f"
done
echo "data ready under $ROOT"
