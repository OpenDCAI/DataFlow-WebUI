# Vision Tools (VT) — implementation specification

VT is the paper's Low-level Perceptual Fidelity metric. It is **not** an LLM score:
it is the normalized mean of the six metrics in VBench's *Video Quality* dimension.

From the paper, §3.2 (Automated Evaluation Protocols):
> Following VBench, we adopt the six metrics under its *Video Quality* dimension.
> We use the official VBench evaluation protocol to compute these metrics, then
> normalize and average them into a single composite score, reported as the
> Vision Tools (VT) score.

All six are computed **per video**, each already normalized to `[0, 1]` by the
official protocol, then averaged with equal weight:

    VT(video) = mean(subject_consistency, background_consistency, motion_smoothness,
                     dynamic_degree, aesthetic_quality, imaging_quality)

## Per-metric algorithms (from the official VBench source)

### 1. subject_consistency  — DINO (ViT-B/16, `facebookresearch/dino`)
- L2-normalize per-frame DINO features.
- For each frame `i >= 1`:
  `sim_prev = cos(f[i-1], f[i])`, `sim_first = cos(f[0], f[i])`,
  each clamped at `max(0.0, .)`; `cur = (sim_prev + sim_first) / 2`.
- Video score = `sum(cur) / (n_frames - 1)`.
  Official source: `sim_per_images = video_sim / (len(images) - 1)`.

### 2. background_consistency — CLIP ViT-B/32
- Same first-frame + consecutive-frame averaging as above, on CLIP image features.
- Video score = `sum(per_frame_sim) / (n_frames - 1)`.

  Verified against the official source: `sim_per_image = video_sim / (len(image_features) - 1)`.
  Do not confuse this with the dataset-level aggregation `sim / cnt`, where `sim` is the sum of
  per-video sums and `cnt` the sum of per-video comparison counts — that is a different quantity.

### 3. motion_smoothness — AMT-S frame interpolation
- Config `AMT-S.yaml`, checkpoint `amt-s.pth`.
- Take every other frame (`range(start, n, 2)`), reconstruct the dropped middle
  frames with `embt = 0.5`.
- Error = mean of `cv2.absdiff(original, interpolated)` over reconstructed frames.
- Score = `(255.0 - error) / 255.0`.

### 4. dynamic_degree — RAFT optical flow
- Sample at ~8 fps: `interval = max(1, round(fps / 8))`.
- Per frame pair: `rad = sqrt(u^2 + v^2)`; frame score = mean of the **top 5%** of `rad`.
- Static/dynamic decision uses resolution- and length-scaled parameters:
  `thres = 6.0 * (scale / 256.0)`, `count_num = round(4 * (count / 16.0))`.
  A video is dynamic if the number of frames whose score exceeds `thres`
  reaches `count_num`.
- **Video score is boolean** (1.0 dynamic / 0.0 static); the dataset score is the mean.

### 5. aesthetic_quality — CLIP ViT-L/14 + LAION aesthetic predictor
- Predictor is `nn.Linear(768, 1)` on L2-normalized CLIP image features.
- Frames batched at 32, `clip_transform(224)`.
- Score = `raw / 10`, then mean over frames.

### 6. imaging_quality — MUSIQ (SPAQ weights)
- Resize mode `longer`: if `max(H, W) > 512`, scale so the longer side is 512.
- Pixels scaled by `/255.`.
- Score = mean over frames, then `/ 100`.

## Notes that matter for reproduction
- `dynamic_degree` is binary per video, so a single video's VT contains a hard
  0/1 term. This is faithful to VBench and must not be "smoothed".
- Every metric is already in `[0, 1]` before averaging; do not re-normalize.
- Frame loading must follow VBench `load_video` semantics (decord, RGB, `T,C,H,W`).
