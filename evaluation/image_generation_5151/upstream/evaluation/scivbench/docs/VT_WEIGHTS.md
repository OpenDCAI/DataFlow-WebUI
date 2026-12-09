# VT runtime and checkpoint setup

Sci-VBench does not vendor or automatically download model weights. By default,
VT looks under `~/.cache/vbench`, matching VBench. Set
`SCIVBENCH_VT_WEIGHTS_DIR` or pass `--weights-dir` to use another root.
`VBENCH_CACHE_DIR` is also honored for compatibility.

Install a CUDA build of PyTorch/torchvision first, then the official VBench
package and its dependencies:

```bash
pip install vbench
```

The `vbench` installation supplies the AMT-S and RAFT architecture code and the
AMT-S YAML config. Checkpoints stay outside this repository.

## Required assets

Paths below are relative to the VT weights root.

| Metric | Local path | Official upstream |
|---|---|---|
| subject consistency | `dino_model/dino_vitbase16_pretrain.pth` | [Facebook Research DINO ViT-B/16](https://dl.fbaipublicfiles.com/dino/dino_vitbase16_pretrain/dino_vitbase16_pretrain.pth) |
| subject consistency architecture | `dino_model/facebookresearch_dino_main/` | [facebookresearch/dino](https://github.com/facebookresearch/dino) (clone; `hubconf.py` must be present) |
| background consistency | `clip_model/ViT-B-32.pt` | [OpenAI CLIP ViT-B/32](https://openaipublic.azureedge.net/clip/models/40d365715913c9da98579312b702a82c18be219cc2a73407c4526f58eba950af/ViT-B-32.pt) |
| aesthetic quality | `clip_model/ViT-L-14.pt` | [OpenAI CLIP ViT-L/14](https://openaipublic.azureedge.net/clip/models/b8cca3fd41ae0c99ba7e8951adf17d267cdb84cd88be6f7c2e0eca1737a03836/ViT-L-14.pt) |
| aesthetic quality | `aesthetic_model/emb_reader/sa_0_4_vit_l_14_linear.pth` | [LAION aesthetic predictor](https://raw.githubusercontent.com/LAION-AI/aesthetic-predictor/main/sa_0_4_vit_l_14_linear.pth) |
| motion smoothness | `amt_model/amt-s.pth` | [AMT-S](https://huggingface.co/lalala125/AMT/resolve/main/amt-s.pth) |
| dynamic degree | `raft_model/models/raft-things.pth` | [RAFT model archive](https://dl.dropboxusercontent.com/s/4j4z58wuv8o0mfz/models.zip) (extract `models/raft-things.pth`) |
| imaging quality | `pyiqa_model/musiq_spaq_ckpt-358bb6af.pth` | [IQA-PyTorch MUSIQ(SPAQ)](https://github.com/chaofengc/IQA-PyTorch/releases/download/v0.1-weights/musiq_spaq_ckpt-358bb6af.pth) |

For a cache rooted at `/models/vbench`, the DINO source setup is:

```bash
git clone https://github.com/facebookresearch/dino \
  /models/vbench/dino_model/facebookresearch_dino_main
```

The manifest prints exact `mkdir`, `curl`, `unzip`, and `git clone` commands
with fully resolved destinations. It never executes them:

```console
$ python -m scivbench_eval.vt.weights \
    --weights-dir /models/vbench --check --commands
[MISSING] dino_vitb16: /models/vbench/dino_model/dino_vitbase16_pretrain.pth
  Run: mkdir -p /models/vbench/dino_model && curl -fL https://dl.fbaipublicfiles.com/dino/dino_vitbase16_pretrain/dino_vitbase16_pretrain.pth -o /models/vbench/dino_model/dino_vitbase16_pretrain.pth
```

Every missing-checkpoint exception includes the same exact command. RAFT's
command downloads `models.zip` and runs `unzip -o` under
`/models/vbench/raft_model`, producing
`/models/vbench/raft_model/models/raft-things.pth`.

Loaders are lazy and process-cached. A subset such as
`--metrics imaging_quality` checks and loads only MUSIQ; unrelated missing
checkpoints do not block it.
