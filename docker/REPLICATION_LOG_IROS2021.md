---
venue: IROS
year: 2021
repo: junyang224__ROBI_Toolkit
url: https://github.com/junyang224/ROBI_Toolkit
commit: 228e67c
paper: "ROBI: A Multi-View Dataset for Reflective Objects in Robotic Bin-Picking"
languages: Python
ros: none
upstream_docker: none
replication_files: Dockerfile, docker/run_demo.sh, docker/fetch_robi.py, docker/run_readers.py, docker/eval_cdr.py
base_image: python:3.8-slim
gpu_required: "no"
data: downloaded Baseline_results.zip (174 MB) + CAD models (1.2 MB) + per-object GT/pose/visibility JSONs and 3 sample views (~35 MB per object, extracted by HTTP range reads from the public 3.6 GB Drive zips)
demo: run the toolkit readers and eval_baselines.py on sample views, then score the released PPF/Line2D/AAE results (ADD/ADD-S < 0.1 d, visibility > 0.6) and compare the correct detection rate with Fig. 9
run_command: "docker build --progress=plain -t osrr/junyang224__robi_toolkit:demo . && docker run --rm --cpus=3 -e NVIDIA_VISIBLE_DEVICES=void --name osrr_robi -v <data>:/data osrr/junyang224__robi_toolkit:demo  (all objects: append python3 docker/eval_cdr.py --data /data --objects all)"
result: partial
result_detail: "rerun 2026-12-10: 29/42 cells scored (Zigzag, Gear, DIN, DSub all 24; Eye_bolt 4/6; Chrome_screw 1/6; Tube_fitting ADD-S 0/6; Tube_fitting and Eye_bolt also scored with discrete-symmetry ADD). Zigzag 6/6 within 0.7 pp of Fig. 9; Gear, DIN and DSub (ADD-S/ADD) 14/24 cells within 3 pp overall, Line2D/AAE up to 15.6 pp off; Eye_bolt ADD-S above the paper by up to 20 pp, discrete ADD within 5 pp"
fixes: "ruamel.yaml pinned to 0.17.21 (inout.py uses yaml.load(Loader=CLoader), removed in 0.18); read_pattern_imgs.py float array index (IndexError on numpy >= 1.12) rounded in an executed copy; per-view JSONs hold several JSON lines (cam_pose + visibility), so inout.load_camPose_info silently returns [], parsed line by line in eval_cdr.py; CDR scorer written (the toolkit has none); dataset zips read through HTTP range requests instead of 3.6 GB downloads; rerun - eval_cdr.py vectorised over pose pairs, exact mean-point prefilter, 2000-point stage before the all-vertex ADD-S, per-cell progress output, --sym adds|discrete|none option"
image_size: 466 MB
build_minutes: 1
work_minutes: 205
date: "2026-12-10"
---

## Summary

The same repository is also the code of the RAL 2021 fusion paper; that replication is in `docker/REPLICATION_LOG_RAL2021.md`.


ROBI_Toolkit is a dataset toolkit. It has four small Python scripts that load ROBI scene images, pattern images, synthetic images and the released baseline poses. It has no algorithm and no metric code: `eval_baselines.py` only prints the GT and estimated 4x4 poses of one view. I built a CPU-only Docker image (python:3.8-slim). The demo fetches a public data subset without any login, runs the unmodified readers and `eval_baselines.py` on sample views, and then computes the paper's correct detection rate (CDR) for the released PPF, LINE-2D and AAE results (AAE is not run). The CDR uses ADD for non-symmetric objects and ADD-S for symmetric ones, accepts a pose below 10 % of the diameter, and counts only GT poses with visibility > 0.6.

For **Zigzag** (all 9 scenes, Ensenso and RealSense, 696 + 438 views) all six (sensor, method) cells match Fig. 9 of the paper within 0.7 percentage points.

The readers ran on sample views of all 7 objects with 0 failures. I also started scoring the other 6 objects (4 of them symmetric, ADD-S). That run was still going after about 45 minutes on 3 cores and was stopped at the time limit, so those 36 cells were not compared. That is why the result is `partial`.

**Rerun (2026-12-10):** the scorer is now vectorised and has tighter exact bounds. Its counts are identical to the earlier runs for Zigzag, Gear, DIN and DSub. All 7 objects are now scored (42 cells with ADD/ADD-S; the last 18 ADD-S cells finished after the agent session, see the Rerun section). Only Zigzag matches Fig. 9 closely. DIN/DSub Line2D come out 4–11 pp below the paper. With ADD-S, the symmetric objects come out above the paper (Gear up to +15.6 pp, Eye_bolt up to +20 pp). With ADD minimised over the discrete symmetries of Table I they come out below it. The paper's exact symmetric metric is therefore not reproduced. The result stays `partial`: the remaining cells were not all scored, and only part of them agree with the paper.

## Repository

- `inout.py`: loaders for the camera yml files (ruamel.yaml), 4x4 pose JSON, list.txt, and depth-to-disparity conversion.
- `read_scene_imgs.py`, `read_pattern_imgs.py`, `read_synthetic_imgs.py`, `eval_baselines.py`: each script is configured by editing variables at its top; there is no CLI.
- `cam/*.yml`: intrinsics for the Ensenso N35 and RealSense D415.
- Data (https://www.trailab.utias.utoronto.ca/robi, public Google Drive links, no form or login): one zip of about 3.6 GB per object. Each contains 9 scenes with GT_world2obj.json, list.txt, and depth/stereo/pattern/RGB images, plus one JSON per view. Also available: CAD and reconstructed models, synthetic data (20 GB per object), and the raw baseline results (174 MB, README link).

## Steps

1. Read the README, the scripts and the paper (arXiv 2105.04112). Sec. IV-B gives the metric: ADD for non-symmetric objects, ADD-S for symmetric ones, correct if below 0.1 x diameter (Table I), CDR over GT poses with visibility > 0.6. Fig. 9 shows the results only as a bar chart; I read the values off it (about ±1 %) and hard-coded them in `eval_cdr.py`.
2. Data access: the Drive confirm page gives the object zips at 3.6–3.7 GB each and Baseline_results.zip at 174 MB, and Drive honours HTTP Range. Rather than download 26 GB, `docker/fetch_robi.py` reads each zip's central directory over HTTP and extracts only what the demo needs: GT_world2obj.json, list.txt, the per-view pose JSONs, and the images of 3 sample views of the first Ensenso scene and the first RealSense scene. This took 7–10 minutes and about 35 MB per object, with 8 threads.
3. Finding: the release has no separate visibility files, but each `*_view_N.json` holds `{"cam_pose": [...]}` followed by one `{"object_i_visibility": v}` line per object. Because of this, the toolkit's `inout.load_camPose_info` (a single `json.load`) raises "Extra data", swallows the error and returns `[]`. The readers therefore load an empty camera pose without any warning (`cam pose loaded: False` in the demo output). `eval_cdr.py` parses these files line by line.
4. Dockerfile: python:3.8-slim with numpy<1.25, opencv-python-headless<4.9, ruamel.yaml==0.17.21 (0.18 removed the `yaml.load(..., Loader=yaml.CLoader)` call used by inout.py), and scipy. The build takes about 22 s.
5. `docker/run_readers.py` runs copies of the tracked scripts with their configuration block replaced, and temporarily restricts list.txt to the downloaded sample views. First run: `read_pattern_imgs.py` failed with `IndexError: only integers ... are valid indices` because `pix_left_x + disparity` is a float. The executed copy now rounds it to an int; the tracked file is unchanged. After that the readers had 0 failures on all 7 objects and both sensors.
6. Wrote the scorer `docker/eval_cdr.py`: one-to-one greedy matching per view, by smallest error. Visibility comes from the Ensenso LEFT JSON or the RealSense Color JSON (the image camera). Zigzag result: see below. A partial run on scenes 1–4 only had given PPF 57.9 %, so the agreement depends on using all scenes.
7. Scoring all objects: ADD-S on the symmetric CAD models (8k–10k vertices, dense bins) was too slow with the naive loop. I added an exact centre-distance prefilter, a 50/500-point screening stage (reject a pair if its screened error is above 0.3 d or 0.15 d, keep the screened value if it is below 0.07 d, otherwise compute the exact value on all vertices), and a 3-process pool. The run over all 7 objects (`--objects all`) was still at 3 x 100 % CPU after about 45 minutes, with host load about 13. It was stopped at the time limit, so it produced no output.
   **Caveat:** the Zigzag numbers below were produced by the earlier exact version of `eval_cdr.py` (vertex-level ADD on every pair, no screening, single process). The final committed version, with the screening stages and the pool, was not re-run on Zigzag before the time limit. For non-symmetric objects the prefilter is exact; the screening thresholds sit 1.5–3x away from the 0.1 d acceptance threshold.

## Result

Default demo (`OBJECTS=Zigzag`), 26 s, host load about 9 (`uptime` 9.03):

```
[readers] read_scene_imgs.py {... 'obj': 'Zigzag', 'sensor': 'Ensenso', 'scene_ids': [1]} -> exit 0
    [check] last view view_2 depth (1024, 1280) min/max mm 271.59375 446.3125 gt objects 11
    [check] stereo (1024, 1280) (1024, 1280) cam pose loaded: False
[readers] eval_baselines.py {... 'method': 'PPF', 'scene_id': 1, 'viewpoint': 0} -> exit 0
sensor    object          method   views GT(v>0.6) correct   CDR%  paper%
Ensenso   Zigzag          PPF        696      5147    2354   45.7    46.0
Ensenso   Zigzag          Line2D     696      5147    2504   48.6    49.0
Ensenso   Zigzag          AAE        696      5147    3260   63.3    64.0
RealSense Zigzag          PPF        438      3287     816   24.8    25.0
RealSense Zigzag          Line2D     438      3287    1305   39.7    40.0
RealSense Zigzag          AAE        438      3287    1983   60.3    60.0
[eval] 6 (sensor, object, method) cells; mean |CDR - paper| = 0.3 pp, max = 0.7 pp
[demo] RESULT: PASS
```

Readers on all 7 objects (`OBJECTS=all`): `[readers] failures: 0` (after the float-index fix). The pattern-correspondence example and the depth ranges (about 271–449 mm for Ensenso, 301–638 mm for RealSense) look plausible.

## How to reproduce

```bash
git clone -b osrr-replication https://github.com/OpenSourceRoboticsRepos/junyang224__ROBI_Toolkit.git
cd junyang224__ROBI_Toolkit
docker build --progress=plain -t osrr/junyang224__robi_toolkit:demo .
mkdir -p <data>
docker run --rm --cpus=3 --name osrr_robi -v <data>:/data osrr/junyang224__robi_toolkit:demo
# more objects (each adds ~35 MB and 7-10 min of range reads; ADD-S scoring of the
# symmetric objects takes a long time on 3 cores):
docker run --rm --cpus=3 --name osrr_robi -e OBJECTS=Zigzag,Gear -v <data>:/data osrr/junyang224__robi_toolkit:demo
docker run --rm --cpus=3 --name osrr_robi -v <data>:/data osrr/junyang224__robi_toolkit:demo \
    python3 docker/eval_cdr.py --data /data --objects all
```

On the first run the data is fetched into `<data>`: Baseline_results (790 MB unzipped), models, and ROBI/<obj>. Later runs skip files that already exist.

## Limitations / notes

- Only Zigzag (non-symmetric, ADD) was compared with Fig. 9. Chrome_screw, Gear, Eye_bolt, Tube_fitting (ADD-S) and DIN/DSub (ADD) were fetched (about 266 MB of JSONs in total) but not scored in time.
- The scorer change described in Steps 7 was not re-verified on Zigzag.
- The paper's values are read off a bar chart (about ±1 %); PASS tolerance is 3 pp.
- Gear is treated as symmetric (ADD-S); Table I calls it "almost" symmetric, so the paper's choice is not stated.
- The matching rule (one-to-one, greedy) is my assumption; the paper does not specify it.
- `read_synthetic_imgs.py` was not run: the synthetic data is 20 GB per object, and the script shows windows with matplotlib.
- The multi-view baselines (README [4], [5], 2023–2026) are outside the IROS 2021 paper and were not evaluated.
- No GPU used; AAE was not run (released results only).

## Rerun (2026-12-10): score all 7 objects

CPU only (`-e NVIDIA_VISIBLE_DEVICES=void`, `--cpus=3`). Host load was about 1 at the start. The image was rebuilt (osrr/junyang224__robi_toolkit:demo, 466 MB, 22 s) and the data cached from the first run was reused.

1. The committed `eval_cdr.py` (screened version) on Zigzag gave exactly the counts of the earlier exact run (2354/2504/3260 and 816/1305/1983), in 4 s. So the screening caveat from Steps 7 is resolved for Zigzag.
2. Gear, DIN_connector and DSub_connector: 150 s. Chrome_screw, Eye_bolt and Tube_fitting were the slow ones. Profiling showed 2–10 s per view on Chrome_screw (up to 791 Line2D hypotheses × 29 GT per view), with 92 % of the time in cKDTree.query for the all-vertex ADD-S. Changes to `docker/eval_cdr.py`:
   - vectorised the error computation over all pose pairs of a view;
   - added exact vertex-mean bounds (ADD >= |Gm - Pm|, ADD-S >= |Gm - Pm| - max|x - m|);
   - added a 2000-point stage that decides pairs more than 0.01 d away from the 0.1 d threshold. Its measured max |error - exact| is 0.0026 d on Chrome_screw and Eye_bolt; only pairs inside the band use all vertices;
   - added per-cell progress output on stderr;
   - added `--sym adds|discrete|none`.
   I tried clipping the nearest-neighbour search with `distance_upper_bound` and reverted it, because it was slower. With the final code the counts for Zigzag, Gear, DIN and DSub are identical to the exact runs, at about 5 s per dense Chrome_screw view.
3. Diagnostics on Gear/DIN/DSub, all at 0.1 d unless stated. One-to-one greedy matching and "any estimate" matching give the same CDR. A 0.15 d threshold or ADD-S for the connectors move the CDR far from the paper (DIN Line2D ADD-S 80.5 % vs paper 47 %), so ADD is right for DIN and DSub. For Gear, plain ADD gives 1.2/32.3/13.9 % (Ensenso). The paper (16.5/46/39) lies between ADD and ADD-S.
4. Discrete-symmetry ADD (`--sym discrete`). Symmetry axes were found by rotating the CAD model onto itself: Chrome_screw z (sampled every 10°), Gear z / 12, Eye_bolt y / 2, Tube_fitting y / 6. Eye_bolt, Tube_fitting and Gear were scored this way (829 s, 1 core).

Results (CDR %, ours / paper Fig. 9; ADD for Zigzag/DIN/DSub):

| object (metric) | Ensenso PPF | Ensenso Line2D | Ensenso AAE | RealSense PPF | RealSense Line2D | RealSense AAE |
|---|---|---|---|---|---|---|
| Zigzag (ADD) | 45.7 / 46 | 48.6 / 49 | 63.3 / 64 | 24.8 / 25 | 39.7 / 40 | 60.3 / 60 |
| DIN_connector (ADD) | 12.1 / 12.5 | 43.2 / 47 | 27.7 / 31 | 19.2 / 21 | 40.4 / 45 | 32.9 / 32.5 |
| DSub_connector (ADD) | 3.5 / 4 | 30.9 / 40 | 12.6 / 15 | 6.2 / 9 | 31.4 / 42 | 15.5 / 18 |
| Gear (ADD-S) | 19.3 / 16.5 | 61.6 / 46 | 50.2 / 39 | 18.0 / 14.5 | 42.3 / 34.5 | 49.4 / 40.5 |
| Gear (discrete ADD) | 13.0 / 16.5 | 36.3 / 46 | 26.5 / 39 | 11.1 / 14.5 | 27.9 / 34.5 | 28.4 / 40.5 |
| Eye_bolt (ADD-S) | 24.1 / 19 | 94.0 / 77 | 66.9 / 47 | 60.6 / 42 | 93.9 / 68 | 62.9 / 31 |
| Eye_bolt (discrete ADD) | 18.0 / 19 | 74.1 / 77 | 42.4 / 47 | 37.3 / 42 | 66.6 / 68 | 27.9 / 31 |
| Tube_fitting (discrete ADD) | 37.3 / 41 | 52.2 / 60 | 36.1 / 45 | 12.3 / 18 | 41.0 / 54.5 | 23.6 / 34 |
| Tube_fitting (ADD-S) | 48.3 / 41 | 82.7 / 60 | 63.4 / 45 | 30.4 / 18 | 79.6 / 54.5 | 54.4 / 34 |
| Chrome_screw (ADD-S) | 18.5 / 6 | 93.0 / 53 | 68.0 / 32 | 78.3 / 41.5 | 92.4 / 69 | 60.4 / 28.5 |

Means over the scored cells. Zigzag, Gear (ADD-S), DIN and DSub (24 cells): mean |diff| 3.9 pp, max 15.6 pp, 14/24 within 3 pp. Eye_bolt, Tube_fitting and Gear with discrete ADD (18 cells): mean 6.4 pp, max 13.5 pp, 3/18 within 3 pp. The remaining ADD-S cells finished after the session (6349 s): Eye_bolt, Tube_fitting and Chrome_screw ADD-S (18 cells) give mean |diff| 22.5 pp, max 40.0 pp, 0/18 within 3 pp, all above the paper. Chrome_screw with discrete ADD was not run. All 42 (sensor, object, method) cells are now scored with ADD/ADD-S.

Interpretation: the non-symmetric Zigzag, and the PPF/AAE cells of DIN and DSub, agree with the paper. The other cells do not. For the symmetric objects the paper's exact symmetric-error definition is not recoverable: ADD-S over-counts and discrete-symmetry ADD under-counts, but discrete ADD matches the paper's pattern much better for Eye_bolt (5 of 6 cells within 5 pp). The DSub/DIN Line2D shortfall (4–11 pp) is not explained by the threshold, the matching rule or the visibility source; possible causes are a different model sampling for ADD or different visibility files used by the authors. Result stays `partial`.
