"""Automatic text-to-image preference / alignment scorers used in round 2 (no torchvision /
open_clip / timm needed; the server venv has none of them and they are binary or pinned).

  PickScore    yuvalkirstain/PickScore_v1 (Kirstain et al., NeurIPS 2023), HF CLIP-H/14:
               100 * cos(image, prompt) -- the official inference code (logit_scale=100).
  HPSv2.1      xswu/HPSv2 HPS_v2.1_compressed.pt (Wu et al. 2023), an OpenCLIP ViT-H/14;
               the OpenCLIP state dict is mapped 1:1 onto transformers' CLIPModel (strict
               load, no missing / unexpected keys); score = cos(image, prompt) as in hpsv2.score.
  ImageReward  zai-org(THUDM)/ImageReward ImageReward.pt (Xu et al., NeurIPS 2023), run with
               the original BLIP/med code from the official `image-reward` 1.5 wheel (we only
               stub the timm/fairscale helpers it imports); same preprocessing and
               normalisation as ImageReward.score().  Verified on the 4 example images of
               the official README (expected 0.58 / 0.27 / -1.41 / -2.03).
  CLIPScore    round-1 CLIP ViT-L/14 CLIPScore (100 * max(cos, 0)), for reference.

Weights are expected under $EVAL_DATA/models (see README for the download commands).
"""
import gc
import os
import sys
import types
from pathlib import Path

import numpy as np
import torch
from PIL import Image

DATA = Path(os.environ.get("EVAL_DATA", "/data/hrm/eval-data/modality_conversion_51114"))
M = DATA / "models"
DEV = "cuda" if torch.cuda.is_available() else "cpu"
MEAN = np.array([0.48145466, 0.4578275, 0.40821073], dtype=np.float32)
STD = np.array([0.26862954, 0.26130258, 0.27577711], dtype=np.float32)
MODEL_INFO = {
    "PickScore": "yuvalkirstain/PickScore_v1 (processor laion/CLIP-ViT-H-14-laion2B-s32B-b79K)",
    "HPSv2.1": "xswu/HPSv2 HPS_v2.1_compressed.pt (OpenCLIP ViT-H-14 mapped to transformers CLIPModel)",
    "ImageReward": "zai-org/ImageReward ImageReward.pt + med_config.json, code from image-reward==1.5 wheel",
    "CLIPScore_L14": "/data/models/Clip/clip-vit-large-patch14, 100*max(cos,0) (same as round 1)",
}


def free():
    gc.collect()
    if DEV == "cuda":
        torch.cuda.empty_cache()


def clip_preprocess(path, n=224):
    """Resize shorter side to n (bicubic), center crop n x n, CLIP mean/std -> CHW tensor."""
    im = Image.open(path).convert("RGB")
    w, h = im.size
    s = n / min(w, h)
    im = im.resize((max(n, round(w * s)), max(n, round(h * s))), Image.BICUBIC)
    w, h = im.size
    left, top = int(round((w - n) / 2.0)), int(round((h - n) / 2.0))
    im = im.crop((left, top, left + n, top + n))
    x = (np.asarray(im, dtype=np.float32) / 255.0 - MEAN) / STD
    return torch.from_numpy(x.transpose(2, 0, 1))


@torch.no_grad()
def _clip_cos(model, tok, paths, prompts, bs=8):
    out = []
    for i in range(0, len(paths), bs):
        px = torch.stack([clip_preprocess(p) for p in paths[i:i + bs]]).to(DEV, torch.float16)
        t = tok(prompts[i:i + bs], padding=True, truncation=True, max_length=77, return_tensors="pt").to(DEV)
        im = torch.nn.functional.normalize(model.get_image_features(pixel_values=px).float(), dim=-1)
        tx = torch.nn.functional.normalize(model.get_text_features(**t).float(), dim=-1)
        out += (im * tx).sum(-1).tolist()
    return out


def pickscore(paths, prompts):
    from transformers import AutoTokenizer, CLIPModel
    model = CLIPModel.from_pretrained(M / "PickScore_v1", torch_dtype=torch.float16).to(DEV).eval()
    tok = AutoTokenizer.from_pretrained(M / "CLIP-ViT-H-14-laion2B-s32B-b79K")
    scale = float(model.logit_scale.exp())
    s = [scale * c for c in _clip_cos(model, tok, paths, prompts)]
    del model
    return s


def openclip_to_hf(sd, n_layers_v, n_layers_t):
    """Map an OpenCLIP (OpenAI-layout) ViT state dict to transformers CLIPModel keys."""
    out = {}

    def block(src, dst):
        w, b = sd[f"{src}.attn.in_proj_weight"], sd[f"{src}.attn.in_proj_bias"]
        for name, ws, bs in zip(("q", "k", "v"), w.chunk(3), b.chunk(3)):
            out[f"{dst}.self_attn.{name}_proj.weight"], out[f"{dst}.self_attn.{name}_proj.bias"] = ws, bs
        pairs = {"attn.out_proj": "self_attn.out_proj", "ln_1": "layer_norm1", "ln_2": "layer_norm2",
                 "mlp.c_fc": "mlp.fc1", "mlp.c_proj": "mlp.fc2"}
        for s_, d_ in pairs.items():
            for p in ("weight", "bias"):
                out[f"{dst}.{d_}.{p}"] = sd[f"{src}.{s_}.{p}"]

    for i in range(n_layers_t):
        block(f"transformer.resblocks.{i}", f"text_model.encoder.layers.{i}")
    for i in range(n_layers_v):
        block(f"visual.transformer.resblocks.{i}", f"vision_model.encoder.layers.{i}")
    out["text_model.embeddings.token_embedding.weight"] = sd["token_embedding.weight"]
    out["text_model.embeddings.position_embedding.weight"] = sd["positional_embedding"]
    for p in ("weight", "bias"):
        out[f"text_model.final_layer_norm.{p}"] = sd[f"ln_final.{p}"]
        out[f"vision_model.pre_layrnorm.{p}"] = sd[f"visual.ln_pre.{p}"]
        out[f"vision_model.post_layernorm.{p}"] = sd[f"visual.ln_post.{p}"]
    out["text_projection.weight"] = sd["text_projection"].t().contiguous()
    out["visual_projection.weight"] = sd["visual.proj"].t().contiguous()
    out["vision_model.embeddings.class_embedding"] = sd["visual.class_embedding"]
    out["vision_model.embeddings.position_embedding.weight"] = sd["visual.positional_embedding"]
    out["vision_model.embeddings.patch_embedding.weight"] = sd["visual.conv1.weight"]
    out["logit_scale"] = sd["logit_scale"]
    return out


def hpsv2(paths, prompts):
    from transformers import AutoTokenizer, CLIPConfig, CLIPModel
    base = M / "CLIP-ViT-H-14-laion2B-s32B-b79K"
    cfg = CLIPConfig.from_pretrained(base)
    model = CLIPModel(cfg)
    ck = torch.load(M / "HPSv2" / "HPS_v2.1_compressed.pt", map_location="cpu", weights_only=True)
    sd = ck.get("state_dict", ck)
    sd = {k[len("module."):] if k.startswith("module.") else k: v for k, v in sd.items()}
    mapped = openclip_to_hf(sd, cfg.vision_config.num_hidden_layers, cfg.text_config.num_hidden_layers)
    buffers = {k for k in model.state_dict() if k.endswith("position_ids")}
    missing, unexpected = model.load_state_dict(mapped, strict=False)
    assert set(missing) <= buffers and not unexpected, (missing, unexpected)
    model = model.to(DEV, torch.float16).eval()
    s = _clip_cos(model, AutoTokenizer.from_pretrained(base), paths, prompts)
    del model, sd, mapped
    return s


def _stub_imagereward_deps():
    """The BLIP code of image-reward imports a few timm / fairscale helpers; provide minimal ones."""
    import torch.nn as nn
    import transformers.modeling_utils  # noqa: F401  (import before the stubs: transformers probes for timm)

    class PatchEmbed(nn.Module):  # timm.layers.PatchEmbed (flatten, no norm)
        def __init__(self, img_size=224, patch_size=16, in_chans=3, embed_dim=768, **_):
            super().__init__()
            self.num_patches = (img_size // patch_size) ** 2
            self.proj = nn.Conv2d(in_chans, embed_dim, kernel_size=patch_size, stride=patch_size)

        def forward(self, x):
            return self.proj(x).flatten(2).transpose(1, 2)

    class DropPath(nn.Identity):  # only used at inference here
        def __init__(self, *a, **k):
            super().__init__()

    def mod(name, **attrs):
        m = types.ModuleType(name)
        m.__dict__.update(attrs)
        sys.modules[name] = m
        return m

    if "timm" not in sys.modules:
        mod("timm"); mod("timm.models")
        mod("timm.models.vision_transformer", _cfg=lambda **k: k, PatchEmbed=PatchEmbed)
        mod("timm.models.registry", register_model=lambda f: f)
        mod("timm.models.layers", trunc_normal_=nn.init.trunc_normal_, DropPath=DropPath)
        mod("timm.models.helpers", named_apply=None, adapt_input_conv=None)
        mod("timm.models.hub", download_cached_file=None)
    if "fairscale" not in sys.modules:
        mod("fairscale"); mod("fairscale.nn"); mod("fairscale.nn.checkpoint")
        mod("fairscale.nn.checkpoint.checkpoint_activations", checkpoint_wrapper=lambda m, *a, **k: m)
    import transformers.modeling_utils as mu
    import transformers.pytorch_utils as pu
    for n in ("apply_chunking_to_forward", "find_pruneable_heads_and_indices", "prune_linear_layer"):
        if not hasattr(mu, n):
            setattr(mu, n, getattr(pu, n))


class _MLP(torch.nn.Module):  # ImageReward.MLP (dropouts are identity at inference)
    def __init__(self, d=768):
        super().__init__()
        L, Dp = torch.nn.Linear, torch.nn.Dropout
        self.layers = torch.nn.Sequential(L(d, 1024), Dp(0.2), L(1024, 128), Dp(0.2), L(128, 64), Dp(0.1),
                                          L(64, 16), L(16, 1))


def load_imagereward():
    _stub_imagereward_deps()
    src = M / "image_reward_src" / "ImageReward" / "models"
    if str(src) not in sys.path:
        sys.path.insert(0, str(src))
    import BLIP.blip as blip_mod  # noqa: E402  (official code from the wheel)
    from BLIP.blip_pretrain import BLIP_Pretrain
    from transformers import BertTokenizer

    def init_tokenizer():  # same as BLIP.init_tokenizer, but from the local bert-base-uncased copy
        tok = BertTokenizer.from_pretrained(str(M / "bert-base-uncased"))
        tok.add_special_tokens({"bos_token": "[DEC]"})
        tok.add_special_tokens({"additional_special_tokens": ["[ENC]"]})
        tok.enc_token_id = tok.additional_special_tokens_ids[0]
        return tok

    blip_mod.init_tokenizer = init_tokenizer
    import BLIP.blip_pretrain as bp
    bp.init_tokenizer = init_tokenizer

    class IR(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.blip = BLIP_Pretrain(image_size=224, vit="large", med_config=str(M / "ImageReward" / "med_config.json"))
            self.mlp = _MLP(768)

    model = IR()
    sd = torch.load(M / "ImageReward" / "ImageReward.pt", map_location="cpu", weights_only=True)
    missing, unexpected = model.load_state_dict(sd, strict=False)
    missing = [k for k in missing if not k.endswith("position_ids")]
    assert not missing, missing[:10]
    if unexpected:
        print("ImageReward unexpected keys (ignored):", unexpected[:5], len(unexpected))
    return model.to(DEV).eval()


@torch.no_grad()
def imagereward(paths, prompts, model=None):
    own = model is None
    model = model or load_imagereward()
    tok = model.blip.tokenizer
    out = []
    for p, prompt in zip(paths, prompts):
        t = tok(prompt, padding="max_length", truncation=True, max_length=35, return_tensors="pt").to(DEV)
        img = clip_preprocess(p).unsqueeze(0).to(DEV)
        emb = model.blip.visual_encoder(img)
        att = torch.ones(emb.size()[:-1], dtype=torch.long, device=DEV)
        h = model.blip.text_encoder(t.input_ids, attention_mask=t.attention_mask, encoder_hidden_states=emb,
                                    encoder_attention_mask=att, return_dict=True).last_hidden_state[:, 0, :].float()
        out.append(float((model.mlp.layers(h) - 0.16717362830052426) / 1.0333394966054072))
    if own:
        del model
    return out


def clipscore_l14(paths, prompts):
    from analyze import Clip
    c = Clip()
    s = (100 * (c.img(paths) * c.txt(prompts)).sum(-1).clamp(min=0)).tolist()
    del c
    return s


SCORERS = {"ImageReward": imagereward, "PickScore": pickscore, "HPSv2.1": hpsv2, "CLIPScore_L14": clipscore_l14}

if __name__ == "__main__":  # self-check on the ImageReward README example
    d = M / "image_reward_src" / "assets"
    prompt = "a painting of an ocean with clouds and birds, day time, low depth field effect"
    expected = {1: 0.58, 2: 0.27, 3: -1.41, 4: -2.03}  # official README output
    ids = [i for i in expected if (d / f"{i}.webp").exists() and (d / f"{i}.webp").stat().st_size]
    imgs = [str(d / f"{i}.webp") for i in ids]
    got = imagereward(imgs, [prompt] * len(imgs))
    print("ImageReward got / expected:", [(i, round(g, 2), expected[i]) for i, g in zip(ids, got)])
    free()
    print("HPSv2.1:", [round(x, 4) for x in hpsv2(imgs, [prompt] * len(imgs))])
    free()
    print("PickScore:", [round(x, 2) for x in pickscore(imgs, [prompt] * len(imgs))])
