#!/usr/bin/env python3
"""Depth-map experiments for the RAL 2021 paper "Probabilistic Multi-View Fusion of
Active Stereo Depth Maps for Robotic Bin-Picking" on the public ROBI data.

The authors' fusion code is NOT in ROBI_Toolkit. This script re-implements, from the
paper's equations, the per-pixel photometric confidence of Sec. III-A, and evaluates
it, together with a simple multi-view depth fusion in image space, against the
released ground-truth depth maps (GT_Depth). It uses the toolkit's own loaders
(inout.load_cam_info, inout.convertDepthToDisparity).

1. Disparity check: the sensor depth is converted to a disparity map with the toolkit
   (inout.convertDepthToDisparity). The 1 - NCC matching cost over a +-K pixel band
   around it is computed on the released pattern-projected stereo pair, and the script
   reports how often the cost minimum lies at the sensor disparity.
2. Photometric confidence (paper Eq. 1-4): c = 1 - NCC, C_MLM = softmax(-c / (2 sigma^2))
   over the band, C = (NCC + 1) / 2 * C_MLM at the sensor disparity. It reports how well C
   separates inlier pixels (|depth - GT| < TAU_IN) from outliers (ROC AUC), and the
   outlier rate in the lowest and highest confidence quartiles.
3. Multi-view fusion in the reference view: the depth maps of all fetched views are
   reprojected into the reference view (camera poses from the per-view JSON). Compared:
   the single view, the plain mean (unweighted, like a TSDF average), the median, and a
   confidence-weighted robust mean, without and with a minimum summed confidence of the
   agreeing candidates (MIN_SUPPORT, analogous to the paper's TSDF weight threshold
   W_thr). This is a simple stand-in, not the paper's voxel-based Gaussian+Uniform
   integration (no geometric uncertainty, no learned inlier model). The metrics follow
   Table I (2 mm inlier threshold) but are taken per pixel on the GT depth map, not on
   meshes: mean |error| over inliers, outliers / GT pixels, and completeness = inliers /
   GT pixels.

Usage:
  eval_fusion.py --data /data/ROBI --objects Zigzag,Chrome_screw --scene 5
Output is printed. Nothing is written unless --out (or $ROBI_OUT) is set; then a
per-object JSON summary goes there.
"""
import argparse
import json
import os
import sys
import warnings

import cv2
import numpy as np

T = os.environ.get('ROBI_TOOLKIT', os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, T)
import inout  # noqa: E402  (toolkit module, needs the path above)

K_BAND = 16        # disparity band +-K around the sensor disparity (pixels)
WIN = 9            # NCC window (pixels)
SIGMA = 0.3        # disparity uncertainty parameter of the MLM (not given in the paper)
TAU_IN = 1.0       # mm, inlier threshold for the confidence analysis
TAU_EVAL = 2.0     # mm, inlier threshold of the paper's Table I metrics
MIN_SUPPORT = 0.5  # minimum summed confidence of agreeing candidates for the weighted fusion


def first_json(path):
    with open(path) as f:
        return json.loads(f.readline())


def load_view(base, sensor, view, unit):
    depth = cv2.imread(os.path.join(base, sensor, 'Depth', 'DEPTH_%s.png' % view), cv2.IMREAD_ANYDEPTH)
    gt = cv2.imread(os.path.join(base, 'GT_Depth', '%s.png' % view), cv2.IMREAD_ANYDEPTH)
    left = cv2.imread(os.path.join(base, sensor, 'StereoPattern', 'LEFT_%s.bmp' % view), cv2.IMREAD_GRAYSCALE)
    right = cv2.imread(os.path.join(base, sensor, 'StereoPattern', 'RIGHT_%s.bmp' % view), cv2.IMREAD_GRAYSCALE)
    # the per-view JSON holds several JSON lines; the first one is the camera pose
    pose = np.array(first_json(os.path.join(base, sensor, 'Depth', 'DEPTH_%s.json' % view))['cam_pose']).reshape(4, 4)
    return dict(depth=depth.astype(np.float64) * unit, gt=gt.astype(np.float64) * unit,
                left=left.astype(np.float32), right=right.astype(np.float32), pose=pose)


def box(img):
    return cv2.boxFilter(img, cv2.CV_32F, (WIN, WIN), normalize=True, borderType=cv2.BORDER_REFLECT)


def ncc_band(left, right, disp, valid):
    """NCC between the left window and the right window at disparity round(disp)+k."""
    h, w = left.shape
    d1 = np.where(valid, np.round(disp), 0).astype(np.float32)
    xs, ys = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    mu_l = box(left)
    var_l = np.maximum(box(left * left) - mu_l * mu_l, 1e-6)
    out = np.empty((2 * K_BAND + 1, h, w), np.float32)
    for i, k in enumerate(range(-K_BAND, K_BAND + 1)):
        rk = cv2.remap(right, xs + d1 + k, ys, cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
        mu_r = box(rk)
        var_r = np.maximum(box(rk * rk) - mu_r * mu_r, 1e-6)
        out[i] = (box(left * rk) - mu_l * mu_r) / np.sqrt(var_l * var_r)
    return np.clip(out, -1, 1)


def confidence(view, cams):
    dinfo, linfo, rinfo = cams
    depth = view['depth']
    valid = depth > 0
    with np.errstate(divide='ignore', invalid='ignore'):
        disp = inout.convertDepthToDisparity(depth.copy(), dinfo['fx'], linfo['cx'], rinfo['cx'],
                                             dinfo['baseline'], dinfo['disparity_shift'])
    ncc = ncc_band(view['left'], view['right'], disp, valid)
    cost = 1.0 - ncc
    e = np.exp(-(cost - cost.min(axis=0)) / (2 * SIGMA ** 2))
    mlm = e[K_BAND] / e.sum(axis=0)
    conf = (ncc[K_BAND] + 1) / 2 * mlm
    peak = np.abs(np.argmax(ncc, axis=0) - K_BAND)
    return np.where(valid, conf, 0.0), peak, valid


def auc(score, label):
    """ROC AUC of score for label==True (rank formulation, ties averaged)."""
    order = np.argsort(score, kind='mergesort')
    s = score[order]
    ranks = np.empty(len(s))
    _, first, counts = np.unique(s, return_index=True, return_counts=True)
    avg = first + (counts - 1) / 2.0 + 1
    ranks[order] = np.repeat(avg, counts)
    npos = label.sum()
    nneg = len(label) - npos
    if npos == 0 or nneg == 0:
        return float('nan')
    return float((ranks[label].sum() - npos * (npos + 1) / 2) / (npos * nneg))


def reproject(src, conf, ref_pose, dinfo, shape):
    """Z-buffer the source depth map into the reference camera; returns depth and confidence."""
    h, w = shape
    v, u = np.nonzero(src['depth'] > 0)
    z = src['depth'][v, u]
    fx, fy, cx, cy = dinfo['fx'], dinfo['fy'], dinfo['cx'], dinfo['cy']
    pts = np.stack([(u - cx) * z / fx, (v - cy) * z / fy, z, np.ones_like(z)])
    rel = np.linalg.inv(ref_pose) @ src['pose']          # camera poses are camera->world
    p = rel @ pts
    zr = p[2]
    ok = zr > 1
    ur = np.round(p[0, ok] / zr[ok] * fx + cx).astype(int)
    vr = np.round(p[1, ok] / zr[ok] * fy + cy).astype(int)
    zr, cr = zr[ok], conf[v[ok], u[ok]]
    inside = (ur >= 0) & (ur < w) & (vr >= 0) & (vr < h)
    ur, vr, zr, cr = ur[inside], vr[inside], zr[inside], cr[inside]
    order = np.argsort(-zr)                               # nearest written last wins
    zbuf = np.full(shape, np.nan)
    cbuf = np.zeros(shape)
    zbuf[vr[order], ur[order]] = zr[order]
    cbuf[vr[order], ur[order]] = cr[order]
    return zbuf, cbuf


def fuse_weighted(zs, cs, min_support=MIN_SUPPORT):
    """Confidence-weighted robust mean: candidates within TAU_IN of the weighted median."""
    z = np.where(np.isnan(zs), np.inf, zs)
    order = np.argsort(z, axis=0)
    zsort = np.take_along_axis(z, order, axis=0)
    csort = np.take_along_axis(np.where(np.isnan(zs), 0, cs), order, axis=0)
    cum = np.cumsum(csort, axis=0)
    total = cum[-1]
    idx = np.argmax(cum >= total / 2, axis=0)
    med = np.take_along_axis(zsort, idx[None], axis=0)[0]
    agree = np.abs(zs - med[None]) < TAU_IN
    wsum = np.where(agree, cs, 0).sum(axis=0)
    with np.errstate(invalid='ignore', divide='ignore'):
        fused = np.where(agree, cs * zs, 0).sum(axis=0) / wsum
    fused[(wsum < min_support) | (wsum <= 0) | (total <= 0)] = np.nan
    return fused


def metrics(est, gt):
    m = gt > 0
    e = est[m]
    has = ~np.isnan(e) & (e > 0)
    err = np.abs(e[has] - gt[m][has])
    inl = err < TAU_EVAL
    n = m.sum()
    return dict(mean_err_mm=float(err[inl].mean()) if inl.any() else float('nan'),
                outlier_pct=100.0 * float((~inl).sum()) / n,
                completeness_pct=100.0 * float(inl.sum()) / n)


def run_object(robi, obj, scene, sensor, cams, unit, ref_idx):
    base = os.path.join(robi, obj, 'Scene_%d' % scene)
    with open(os.path.join(base, sensor, 'FETCHED_VIEWS.txt')) as f:
        views = f.read().split()
    data = {v: load_view(base, sensor, v, unit) for v in views}
    print('[fusion] %s Scene_%d: %d views %s' % (obj, scene, len(views), ' '.join(views)))

    confs, peak_ok, scores, labels = {}, [], [], []
    for v in views:
        c, peak, valid = confidence(data[v], cams)
        confs[v] = c
        gt = data[v]['gt']
        m = valid & (gt > 0)
        err = np.abs(data[v]['depth'][m] - gt[m])
        peak_ok.append((peak[valid] <= 1).mean())
        scores.append(c[m])
        labels.append(err < TAU_IN)
    scores, labels = np.concatenate(scores), np.concatenate(labels)
    a = auc(scores, labels)
    q1, q3 = np.percentile(scores, [25, 75])
    out_low = 100 * (~labels[scores <= q1]).mean()
    out_high = 100 * (~labels[scores >= q3]).mean()
    print('[fusion]   NCC minimum cost within +-1 px of the sensor disparity: %.1f %% of valid pixels'
          % (100 * np.mean(peak_ok)))
    print('[fusion]   sensor depth vs GT: %d pixels, outliers (>= %.1f mm) %.2f %%'
          % (len(labels), TAU_IN, 100 * (~labels).mean()))
    print('[fusion]   confidence ROC AUC (inlier vs outlier) %.3f; outlier rate in lowest / highest '
          'confidence quartile %.2f %% / %.2f %%' % (a, out_low, out_high))

    ref = views[min(ref_idx, len(views) - 1)]
    shape = data[ref]['depth'].shape
    zs, cs = [], []
    for v in views:
        if v == ref:
            z = np.where(data[v]['depth'] > 0, data[v]['depth'], np.nan)
            c = confs[v]
        else:
            z, c = reproject(data[v], confs[v], data[ref]['pose'], cams[0], shape)
        zs.append(z)
        cs.append(c)
    zs, cs = np.stack(zs), np.stack(cs)
    gt = data[ref]['gt']
    with np.errstate(all='ignore'):
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', RuntimeWarning)
            results = {
                'single view': metrics(data[ref]['depth'], gt),
                'mean (unweighted)': metrics(np.nanmean(zs, axis=0), gt),
                'median': metrics(np.nanmedian(zs, axis=0), gt),
                'conf-weighted': metrics(fuse_weighted(zs, cs, 0.0), gt),
                'conf-weighted+support': metrics(fuse_weighted(zs, cs), gt),
            }
    print('[fusion]   fusion of %d views into reference %s (GT pixels: %d)' % (len(views), ref, (gt > 0).sum()))
    print('[fusion]   %-22s %12s %12s %15s' % ('method', 'mean err mm', 'outliers %', 'completeness %'))
    for name, r in results.items():
        print('[fusion]   %-22s %12.3f %12.2f %15.2f' % (name, r['mean_err_mm'], r['outlier_pct'], r['completeness_pct']))
    return dict(object=obj, scene=scene, views=views, reference=ref, ncc_peak_pct=100 * float(np.mean(peak_ok)),
                auc=a, outlier_low_q_pct=out_low, outlier_high_q_pct=out_high, fusion=results)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--data', default=os.path.join(os.environ.get('DATA', '/data'), 'ROBI'))
    ap.add_argument('--objects', default='Zigzag,Chrome_screw')
    ap.add_argument('--scene', type=int, default=5)
    ap.add_argument('--ref', type=int, default=3, help='index of the reference view among the fetched views')
    ap.add_argument('--out', default=os.environ.get('ROBI_OUT', ''))
    args = ap.parse_args()

    sensor = 'Ensenso'
    cams = tuple(inout.load_cam_info(os.path.join(T, 'cam', '%s_%s.yml' % (sensor, s)))
                 for s in ('DEPTH', 'LEFT', 'RIGHT'))
    unit = cams[0]['depth_unit']
    summary = [run_object(args.data, o, args.scene, sensor, cams, unit, args.ref) for o in args.objects.split(',')]

    checks = []
    for s in summary:
        f = s['fusion']
        checks.append(('%s disparity convention (NCC peak at sensor disparity > 50 %%)' % s['object'], s['ncc_peak_pct'] > 50))
        checks.append(('%s confidence separates inliers (AUC > 0.5)' % s['object'], s['auc'] > 0.5))
        # paper's claim (Table I): lower error and fewer outliers than plain TSDF averaging
        checks.append(('%s conf-weighted fusion: lower mean error than unweighted mean' % s['object'],
                       f['conf-weighted']['mean_err_mm'] < f['mean (unweighted)']['mean_err_mm']))
        checks.append(('%s conf-weighted fusion: fewer outliers than unweighted mean' % s['object'],
                       f['conf-weighted']['outlier_pct'] < f['mean (unweighted)']['outlier_pct']))
    for name, ok in checks:
        print('[fusion] check: %-74s %s' % (name, 'ok' if ok else 'FAIL'))
    if args.out:
        os.makedirs(args.out, exist_ok=True)
        with open(os.path.join(args.out, 'fusion_summary.json'), 'w') as f:
            json.dump(summary, f, indent=1)
    passed = all(ok for _, ok in checks)
    print('[demo] RESULT: %s' % ('PASS' if passed else 'FAIL'))
    return 0 if passed else 1


if __name__ == '__main__':
    sys.exit(main())
