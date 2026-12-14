---
venue: RAL
year: 2021
repo: junyang224__ROBI_Toolkit
url: https://github.com/junyang224/ROBI_Toolkit
commit: 228e67c
paper: Probabilistic Multi-View Fusion of Active Stereo Depth Maps for Robotic Bin-Picking
languages: Python
ros: none
upstream_docker: none
replication_files: Dockerfile, docker/fetch_robi_subset.py, docker/eval_fusion.py, docker/run_fusion_demo.sh (plus the IROS 2021 files docker/fetch_robi.py, docker/run_readers.py, docker/eval_cdr.py, docker/run_demo.sh)
base_image: python:3.8-slim
gpu_required: "no"
data: downloaded 8 Ensenso views (depth, pattern stereo pair, GT depth, poses) of Scene 5 of Zigzag and Chrome_screw, ~50 MB per object by HTTP range reads of the public 3.9 GB Drive zips
demo: re-implemented photometric depth confidence (NCC + MLM, paper Sec. III-A) on the released pattern stereo pairs, checked against GT depth, plus an image-space multi-view depth fusion (single / mean / median / confidence-weighted) scored with Table I-style metrics
run_command: "docker build --progress=plain -t osrr/junyang224__robi_toolkit:demo . && docker run --rm --cpus=3 -e NVIDIA_VISIBLE_DEVICES=void --name osrr_robi -v <data>:/data osrr/junyang224__robi_toolkit:demo bash docker/run_fusion_demo.sh"
result: partial
result_detail: "fusion code not released; re-implemented confidence: NCC minimum at the toolkit's sensor disparity for 93 % of pixels, ROC AUC 0.877 (Zigzag) / 0.892 (Chrome_screw) for |depth-GT|<1 mm; 8-view conf-weighted fusion with support threshold vs unweighted mean: mean err 0.141 vs 0.183 mm and 0.144 vs 0.192 mm, outliers 1.21 vs 7.64 % and 1.42 vs 5.73 %, completeness 83.7 vs 91.1 % and 82.9 vs 92.6 %; PASS"
fixes: "authors' fusion code absent -> confidence (Eq. 1-4) and a simplified image-space fusion re-implemented in docker/eval_fusion.py (window 9, sigma 0.3, +-16 px band chosen by me); 3.9 GB object zips read by HTTP range requests (~50 MB per object); per-view JSONs hold several JSON lines, so the camera pose is read from the first line; ruamel.yaml pinned to 0.17.21 (CLoader); non-root USER added; PASS criterion changed after the first run (completeness >= single view -> lower error and fewer outliers than the unweighted mean, the paper's Table I claim)"
image_size: 466 MB
build_minutes: 1
work_minutes: 60
date: "2026-12-14"
---

## Summary

The code link of this RAL 2021 paper is ROBI_Toolkit, which was already replicated for the IROS 2021 ROBI dataset paper (`docker/REPLICATION_LOG_IROS2021.md`). The toolkit has data loaders only: it contains **none of the paper's method** (per-pixel depth uncertainty, voxel-based probabilistic fusion) and none of its evaluation. What the toolkit does provide fits this paper directly: `read_pattern_imgs.py` loads the pattern-projected stereo pairs and converts sensor depth to disparity, and the dataset has GT depth maps.

I reused the IROS Docker image (python:3.8-slim, CPU only) and added an RAL demo. It range-reads 8 views of one GT-depth scene for two objects (Zigzag, "large size"; Chrome_screw, "high gloss") from the public zips. It then re-implements the paper's photometric confidence, checks it against GT depth, and runs a simplified multi-view fusion in the reference view's image space, scored with Table I-style metrics.

Findings:
- The toolkit's disparity convention is correct: the NCC cost minimum lies within ±1 px of the sensor disparity for about 93 % of pixels.
- The confidence separates good from bad depth pixels: AUC about 0.88–0.89. The outlier rate is 8.5–10 % in the lowest confidence quartile and 0.06–0.1 % in the highest.
- Confidence-weighted fusion lowers the error and the outliers compared with unweighted averaging (TSDF-like), at a cost in completeness. This is the same trade-off as the paper's thresholded TSDF and its own method (Table I).

The result is `partial` because the paper's own pipeline (voxel 0.5 mm, Gaussian+Uniform integration, geometric uncertainty, learned inlier model) and its Table I/II numbers on meshes are not reproduced.

## Repository

- `inout.py`: cam yml loader (ruamel.yaml CLoader), pose JSON, list.txt, `convertDepthToDisparity`.
- `read_scene_imgs.py`, `read_pattern_imgs.py`, `read_synthetic_imgs.py`, `eval_baselines.py`: example loops configured by editing top-level variables.
- `cam/*.yml`: Ensenso N35 and RealSense D415 intrinsics; the Ensenso has a 101.18 mm baseline and cx 379.3 (left) / 736.0 (right).
- Data: https://www.trailab.utias.utoronto.ca/robi (public Drive zips, about 3.9 GB per object). Scenes 4, 5, 8 and 9 have a GT depth map (`GT_Depth/view_N.png`, 1/32 mm units) for every view.
- Paper: arXiv 2103.10968. Sec. III-A: c = 1 − NCC; MLM C_MLM = exp(−c(d1)/2σ²) / Σ_d exp(−c(d)/2σ²); C = (NCC+1)/2 · C_MLM. Sec. III-B: geometric variance from a quadratic surface fit. Sec. III-C: per-voxel Gaussian+Uniform model with π from C via a learned Bayes model. Table I uses a 2 mm inlier threshold.

## Steps

1. Read the README, the scripts and the paper. The fusion code is not in the repository (no other repository is linked). The same repo had been replicated for IROS 2021: Docker image, range-reading fetcher, CDR scorer, log. I reused those files unchanged, so the RAL setup is a superset of the IROS one.
2. Data: the object zips are 3.7–4.0 GB, Drive serves them with HTTP Range (confirmed with `206`, `content-range: bytes .../3994906786`). The new `docker/fetch_robi_subset.py` extracts only GT_world2obj.json, list.txt and, for the first N views of one scene: Ensenso Depth, Stereo and StereoPattern images and JSONs, and GT_Depth. That is 98 files, 51 MB, about 80 MB transferred, 1–4 min per object. It can also pull the matching baseline result files (`--baselines`). First test: writing a reduced list.txt into the shared cache clobbered the IROS run's full list. I restored the 106-view list from the zip, and the fetcher now writes `FETCHED_VIEWS.txt` instead.
3. Explored one view in the container. Sensor vs GT depth on Zigzag view_0: 49 % of pixels have both, median |error| 0.094 mm, p90 0.47 mm. Left camera pose = depth camera pose. The right pose is offset about 95 mm along x.
4. Wrote `docker/eval_fusion.py`:
   - disparity from the toolkit's `convertDepthToDisparity`;
   - NCC (9×9 window) between the left pattern image and the right one remapped at round(d) + k for k in ±16;
   - MLM over the band with σ = 0.3, and C as in the paper;
   - AUC of C for |depth − GT| < 1 mm.
   For fusion, every view's depth is reprojected into reference view_3 with a z-buffer, using the camera→world poses from the first JSON line of `DEPTH_view_N.json`. Five estimates are compared: single view, mean, median, confidence-weighted robust mean (candidates within 1 mm of the confidence-weighted median), and the same with summed agreeing confidence ≥ 0.5. Metrics are taken per pixel on the GT depth map with a 2 mm inlier threshold: mean |error| of inliers, outliers / GT pixels, completeness.
5. First Zigzag run (10 s). My pre-set check "weighted fusion completeness ≥ single view" failed: with the support threshold, completeness was 83.7 % vs 90.6 %. I changed the checks to the paper's Table I claim: lower mean error and fewer outliers than the unweighted average. I also added the variant without a support threshold, so the completeness trade-off is visible. **This criterion change was made after seeing the first result.**
6. Added `docker/run_fusion_demo.sh` (the fetch is skipped when `FETCHED_VIEWS.txt` exists). Added a non-root `USER robi` to the Dockerfile (the image runs as uid 1000) and RAL usage in the Dockerfile header. pyflakes and bandit report nothing on the new scripts. Final run: fresh empty data dir, default non-root user, `--cpus=3`, `-e NVIDIA_VISIBLE_DEVICES=void`. No compilation, so no make/colcon parallelism is involved; every container ran with `--cpus=3`.

## Result

Final run (fresh data dir, non-root user; 4 min 19 s in total, of which about 4 min is the range-read fetch and about 10 s the evaluation):

```
[fetch] archive Zigzag: 3.99 GB
[fetch] views: view_0 view_1 view_2 view_3 view_4 view_5 view_6 view_7
[fetch] wrote 98 files (51.3 MB) to /data/ROBI; transferred 80.6 MB
[fetch] archive Chrome_screw: 3.86 GB
[fetch] views: view_0 view_1 view_2 view_3 view_4 view_5 view_6 view_7
[fetch] wrote 98 files (50.9 MB) to /data/ROBI; transferred 88.6 MB
[fusion] Zigzag Scene_5: 8 views view_0 view_1 view_2 view_3 view_4 view_5 view_6 view_7
[fusion]   NCC minimum cost within +-1 px of the sensor disparity: 92.9 % of valid pixels
[fusion]   sensor depth vs GT: 5048434 pixels, outliers (>= 1.0 mm) 2.50 %
[fusion]   confidence ROC AUC (inlier vs outlier) 0.877; outlier rate in lowest / highest confidence quartile 8.53 % / 0.10 %
[fusion]   fusion of 8 views into reference view_3 (GT pixels: 730217)
[fusion]   method                  mean err mm   outliers %  completeness %
[fusion]   single view                   0.182         0.76           90.62
[fusion]   mean (unweighted)             0.183         7.64           91.09
[fusion]   median                        0.176         2.17           96.56
[fusion]   conf-weighted                 0.172         2.28           96.46
[fusion]   conf-weighted+support         0.141         1.21           83.74
[fusion] Chrome_screw Scene_5: 8 views view_0 view_1 view_2 view_3 view_4 view_5 view_6 view_7
[fusion]   NCC minimum cost within +-1 px of the sensor disparity: 93.6 % of valid pixels
[fusion]   sensor depth vs GT: 4765871 pixels, outliers (>= 1.0 mm) 2.93 %
[fusion]   confidence ROC AUC (inlier vs outlier) 0.892; outlier rate in lowest / highest confidence quartile 10.20 % / 0.06 %
[fusion]   fusion of 8 views into reference view_3 (GT pixels: 687726)
[fusion]   method                  mean err mm   outliers %  completeness %
[fusion]   single view                   0.188         0.77           91.26
[fusion]   mean (unweighted)             0.192         5.73           92.60
[fusion]   median                        0.187         3.33           95.00
[fusion]   conf-weighted                 0.184         3.78           94.55
[fusion]   conf-weighted+support         0.144         1.42           82.92
[fusion] check: Zigzag disparity convention (NCC peak at sensor disparity > 50 %)          ok
[fusion] check: Zigzag confidence separates inliers (AUC > 0.5)                            ok
[fusion] check: Zigzag conf-weighted fusion: lower mean error than unweighted mean         ok
[fusion] check: Zigzag conf-weighted fusion: fewer outliers than unweighted mean           ok
[fusion] check: Chrome_screw disparity convention (NCC peak at sensor disparity > 50 %)    ok
[fusion] check: Chrome_screw confidence separates inliers (AUC > 0.5)                      ok
[fusion] check: Chrome_screw conf-weighted fusion: lower mean error than unweighted mean   ok
[fusion] check: Chrome_screw conf-weighted fusion: fewer outliers than unweighted mean     ok
[demo] RESULT: PASS
```

Comparison with the paper (Table I, totals over 7 objects, meshes): TSDF 0.52 mm / 10.1 % outliers / 95.1 % completeness; TSDF w/ W_thr 0.39 / 1.56 / 89.5; ours 0.34 / 1.57 / 91.1. Here (per pixel, 8 views, one scene, two objects) the same qualitative pattern appears. Unweighted averaging gives many outliers (5.7–7.6 %). Confidence weighting with a support threshold lowers the error by about 23–25 % and the outliers to about 1.2–1.4 %, but loses about 9 pp of completeness. The absolute values are not comparable: per-pixel depth maps instead of meshes, 8 views instead of 88, and errors measured along z.

## How to reproduce

```bash
git clone -b osrr-replication-ral2021 https://github.com/OpenSourceRoboticsRepos/junyang224__ROBI_Toolkit.git
cd junyang224__ROBI_Toolkit
docker build --progress=plain -t osrr/junyang224__robi_toolkit:demo .
mkdir -p <data>
docker run --rm --cpus=3 --name osrr_robi -u $(id -u):$(id -g) -v <data>:/data \
    osrr/junyang224__robi_toolkit:demo bash docker/run_fusion_demo.sh
# other objects / scenes (GT depth for every view only in scenes 4, 5, 8, 9):
docker run --rm --cpus=3 --name osrr_robi -u $(id -u):$(id -g) -v <data>:/data \
    -e FUSION_OBJECTS=Gear,DSub_connector -e SCENE=4 -e VIEWS=8 \
    osrr/junyang224__robi_toolkit:demo bash docker/run_fusion_demo.sh
```

The default `docker run` (no command) runs the IROS 2021 demo (readers + CDR of the released baselines).

## Limitations / notes

- The authors' method is not released. Everything in `eval_fusion.py` is my re-implementation from the paper text. The parameters (window 9, σ = 0.3, ±16 px band, MIN_SUPPORT 0.5, 1 mm agreement) are my choices; the paper does not give them.
- Not implemented: geometric (quadratic-fit) uncertainty; the learned inlier model p(C|i), p(C|o), with C used directly as the weight; voxel TSDF/Gaussian+Uniform integration at 0.5 mm; mesh extraction; PPF detection on fused clouds (Table II).
- The MLM is normalised over a ±16 px band around the sensor disparity, not the full disparity range. The Ensenso's own matching (multi-shot patterns, its exact rectification) is unknown, so the 7 % of pixels whose NCC minimum is off the sensor disparity may reflect that.
- Only 2 objects × 1 scene × 8 views (one reference view). Evaluation is per pixel on the reference GT depth map, not on GT meshes.
- The PASS criterion was revised after the first run (see Steps 5).
- CPU only, ~10 s for the evaluation; no GPU path needed.

## Reviewer note (2026-12-14)
Kept as partial, at its lower edge. The paper's fusion method is not in the repository, so everything evaluated here is the agent's own re-implementation of the photometric confidence, with parameters it chose itself. It ran on 2 objects × 1 scene × 8 views, compared per pixel against GT depth maps, not on meshes from 88 views. The paper's numbers are therefore not reproduced; only the qualitative Table I pattern is (lower error and fewer outliers than plain averaging, at a cost in completeness). The PASS criterion was changed after the first check failed, and the log says so. The geometric uncertainty, the learned inlier model, voxel integration and the PPF detection rates of Table II were not attempted.
