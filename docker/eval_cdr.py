#!/usr/bin/env python3
"""Correct detection rate (CDR) of the released ROBI baseline results (PPF, Line2D, AAE),
following Sec. IV-B of the ROBI paper (IROS 2021):
  * ADD for non-symmetric objects, ADD-S for symmetric ones;
  * a pose is correct if ADD(-S) < 10% of the object diameter (Table I);
  * a GT pose is counted only if its visibility score in that view is > 0.6
    (scores are stored in the per-view camera-pose JSON files of the dataset).
Poses are loaded with the toolkit's own inout.load_objPose (as in eval_baselines.py).
Matching: one-to-one, greedy by smallest error.
Symmetric objects: --sym adds (default, ADD-S as in the paper text), discrete (ADD minimised
over the symmetry rotations of Table I) or none (plain ADD).

  eval_cdr.py --data /data [--objects Zigzag|all] [--sensors Ensenso,RealSense] [--sym adds|discrete|none] [--jobs 3]
"""
import argparse, json, os, re, sys, struct
import numpy as np
from scipy.spatial import cKDTree
sys.path.insert(0, os.environ.get('ROBI_TOOLKIT', '/opt/ROBI_Toolkit'))
import inout  # noqa: E402  (toolkit module)

# Table I of the paper
DIAMETER = {'Zigzag': 76.2, 'Chrome_screw': 29.1, 'Gear': 36.8, 'Eye_bolt': 47.2,
            'Tube_fitting': 24.5, 'DIN_connector': 32.5, 'DSub_connector': 30.2}
SYMMETRIC = {'Chrome_screw', 'Gear', 'Eye_bolt', 'Tube_fitting'}  # Gear: "almost" symmetric
# symmetry axis (model frame, found by rotating the CAD model onto itself) and order (Table I;
# infinite sampled every 10 deg), used by --sym discrete
SYM_AXIS = {'Chrome_screw': ('z', 36), 'Gear': ('z', 12), 'Eye_bolt': ('y', 2), 'Tube_fitting': ('y', 6)}
# Fig. 9 of the paper, read off the bar chart (approx., +-1 %): (PPF, Line2D, AAE)
PAPER = {'Ensenso': {'Zigzag': (46, 49, 64), 'Chrome_screw': (6, 53, 32), 'Gear': (16.5, 46, 39),
                     'Eye_bolt': (19, 77, 47), 'Tube_fitting': (41, 60, 45), 'DIN_connector': (12.5, 47, 31),
                     'DSub_connector': (4, 40, 15)},
         'RealSense': {'Zigzag': (25, 40, 60), 'Chrome_screw': (41.5, 69, 28.5), 'Gear': (14.5, 34.5, 40.5),
                       'Eye_bolt': (42, 68, 31), 'Tube_fitting': (18, 54.5, 34), 'DIN_connector': (21, 45, 32.5),
                       'DSub_connector': (9, 42, 18)}}
METHODS = ('PPF', 'Line2D', 'AAE')


def load_stl(path):
    b = open(path, 'rb').read()
    if b[:5] == b'solid' and b'facet' in b[:400]:
        v = np.array([[float(x) for x in l.split()[1:4]] for l in b.decode(errors='ignore').splitlines()
                      if l.strip().startswith('vertex')])
    else:
        n = struct.unpack('<I', b[80:84])[0]
        a = np.frombuffer(b[84:84 + 50 * n], dtype=np.dtype([('n', '<3f4'), ('v', '<9f4'), ('a', '<u2')]))
        v = a['v'].reshape(-1, 3).astype(np.float64)
    return np.unique(np.round(v, 5), axis=0)


def load_view_json(path):
    """first line: {"cam_pose": [...]}, then one {"object_i_visibility": v} per line"""
    vis = {}
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line: continue
            d = json.loads(line)
            for k, val in d.items():
                m = re.match(r'object_(\d+)_visibility', k)
                if m: vis['Object_' + m.group(1)] = float(val)
    return vis


def sym_rotations(obj):
    from scipy.spatial.transform import Rotation
    ax, n = SYM_AXIS[obj]
    return Rotation.from_euler(ax, 360.0 / n * np.arange(n), degrees=True).as_matrix()


def errors(pts, tree, gts, ests, sym, diam, syms=None):
    """ADD (sym=False) or ADD-S (sym=True) for every (GT, estimate) pair; pairs that
    cannot be correct (error >= 0.1 d) are left at inf without the full computation:
      1. exact prefilters: model points lie within r of the bounding-box centre c, so if the
         two transformed centres are > 2r + 0.1 d apart every point distance exceeds 0.1 d;
         with the vertex mean m: ADD >= |G m - P m| and ADD-S >= |G m - P m| - max|x - m|;
      2. coarse screen on ~50 evenly strided points (reject if > 0.3 d), then
         screening on ~500 evenly strided model points: pairs whose screened error is
         > 0.15 d are rejected, pairs < 0.07 d keep the screened error (clearly correct);
      3. ~2000 strided points for the rest (measured |error - exact| <= 0.003 d on
         Chrome_screw/Eye_bolt): kept if it is more than 0.01 d away from 0.1 d;
      4. only the pairs within 0.01 d of the threshold get the exact error on all vertices.
    syms (k,3,3): instead of ADD-S, ADD minimised over the object's discrete symmetries
    S_k (min_k mean |G x - P S_k x|), screened the same way on the point subsets."""
    E = np.full((len(gts), len(ests)), np.inf)
    c = 0.5 * (pts.min(0) + pts.max(0))
    r = np.linalg.norm(pts - c, axis=1).max()
    sub = pts[::max(1, len(pts) // 500)]
    sub2 = pts[::max(1, len(pts) // 2000)]
    sub0 = pts[::max(1, len(pts) // 50)]
    G = np.array(gts); P = np.array(ests)
    cg = np.einsum('nij,j->ni', G[:, :3, :3], c) + G[:, :3, 3]
    ce = np.einsum('nij,j->ni', P[:, :3, :3], c) + P[:, :3, 3]
    near = np.linalg.norm(cg[:, None] - ce[None], axis=2) <= 2 * r + 0.1 * diam
    # tighter exact bounds with the vertex mean m (r_m = max |x - m|):
    #   ADD   = mean |G x - P x|      >= |G m - P m|
    #   ADD-S = mean |G x - P y(x)|  >= |G m - mean P y(x)| >= |G m - P m| - r_m
    m = pts.mean(0); rm = np.linalg.norm(pts - m, axis=1).max()
    gm = np.einsum('nij,j->ni', G[:, :3, :3], m) + G[:, :3, 3]
    em = np.einsum('nij,j->ni', P[:, :3, :3], m) + P[:, :3, 3]
    dm = np.linalg.norm(gm[:, None] - em[None], axis=2)
    if syms is None:
        near &= dm < 0.1 * diam + (rm if sym else 0.0)

    def err(X, I, J):
        """error of the pairs (G[I], P[J]) on the model points X, vectorised over pairs"""
        out = np.empty(len(I))
        chunk = max(1, 400000 // len(X))
        for s0 in range(0, len(I), chunk):
            Gi, Pj = G[I[s0:s0 + chunk]], P[J[s0:s0 + chunk]]
            xg = np.einsum('pij,nj->pni', Gi[:, :3, :3], X) + Gi[:, None, :3, 3]
            if syms is not None:  # ADD over discrete symmetries: min_k mean |G x - P S_k x|
                e = np.full(len(Gi), np.inf)
                for S in syms:
                    xe = np.einsum('pij,nj->pni', Pj[:, :3, :3] @ S, X) + Pj[:, None, :3, 3]
                    e = np.minimum(e, np.linalg.norm(xe - xg, axis=2).mean(1))
            elif sym:  # GT points expressed in the estimate's model frame, closest model point
                q = np.einsum('pni,pij->pnj', xg - Pj[:, None, :3, 3], Pj[:, :3, :3])
                e = tree.query(q.reshape(-1, 3), k=1, workers=1)[0].reshape(len(Gi), -1).mean(1)
            else:
                xe = np.einsum('pij,nj->pni', Pj[:, :3, :3], X) + Pj[:, None, :3, 3]
                e = np.linalg.norm(xe - xg, axis=2).mean(1)
            out[s0:s0 + chunk] = e
        return out

    I, J = np.nonzero(near)
    keep = err(sub0, I, J) <= 0.3 * diam
    I, J = I[keep], J[keep]
    e = err(sub, I, J)
    keep = e <= 0.15 * diam
    I, J, e = I[keep], J[keep], e[keep]
    border = np.nonzero(e >= 0.07 * diam)[0]
    if len(pts) > 2 * len(sub2) and len(border):
        e[border] = err(sub2, I[border], J[border])
        border = border[np.abs(e[border] - 0.1 * diam) <= 0.01 * diam]
    if len(border):
        e[border] = err(pts, I[border], J[border])
    E[I, J] = e
    return E


def evaluate(data, obj, sensor, method, pts, tree, symmode='adds'):
    rdir = os.path.join(data, 'Baseline_results', sensor, obj, method)
    if not os.path.isdir(rdir):
        # the zip uses DIN_Connector for Ensenso
        alt = [d for d in os.listdir(os.path.join(data, 'Baseline_results', sensor)) if d.lower() == obj.lower()]
        if not alt: return None
        rdir = os.path.join(data, 'Baseline_results', sensor, alt[0], method)
    thr = 0.1 * DIAMETER[obj]
    sym = obj in SYMMETRIC and symmode != 'none'
    syms = sym_rotations(obj) if sym and symmode == 'discrete' else None
    n_gt = n_ok = n_views = n_missing = 0
    for sc in sorted(os.listdir(rdir), key=lambda s: int(s[5:])):
        sid = int(sc[5:])
        scene = os.path.join(data, 'ROBI', obj, f'Scene_{sid}')
        gt = inout.load_objPose(os.path.join(scene, 'GT_world2obj.json'))
        if not gt: n_missing += 1; continue
        for vf in os.listdir(os.path.join(rdir, sc)):
            view = vf[:-5]
            cand = [os.path.join(scene, sensor, 'Stereo', f'LEFT_{view}.json'),
                    os.path.join(scene, sensor, 'Color', f'RGB_{view}.json'),
                    os.path.join(scene, sensor, 'Depth', f'DEPTH_{view}.json')]
            vp = next((c for c in cand if os.path.exists(c)), None)
            if vp is None: n_missing += 1; continue
            vis = load_view_json(vp)
            keys = [k for k in gt if vis.get(k, 0.0) > 0.6]
            est = inout.load_objPose(os.path.join(rdir, sc, vf))
            n_views += 1
            n_gt += len(keys)
            if not keys or not est: continue
            E = errors(pts, tree, [gt[k] for k in keys], list(est.values()), sym, DIAMETER[obj], syms)
            # greedy one-to-one matching
            while True:
                i, j = np.unravel_index(np.argmin(E), E.shape)
                if E[i, j] >= thr: break
                n_ok += 1; E[i, :] = np.inf; E[:, j] = np.inf
    return dict(views=n_views, gt=n_gt, correct=n_ok, missing=n_missing,
                cdr=100.0 * n_ok / n_gt if n_gt else float('nan'))


def run_cell(args):
    data, sensor, obj, m, symmode = args
    pts = load_stl(os.path.join(data, 'models', f'{obj}.stl'))
    return evaluate(data, obj, sensor, m, pts, cKDTree(pts), symmode)


def run_cell_k(kc):
    return kc[0], run_cell(kc[1])


if __name__ == '__main__':
    import time
    from multiprocessing import Pool
    ap = argparse.ArgumentParser()
    ap.add_argument('--data', default='/data')
    ap.add_argument('--objects', default='Zigzag')
    ap.add_argument('--sensors', default='Ensenso,RealSense')
    ap.add_argument('--jobs', type=int, default=3)
    ap.add_argument('--sym', default='adds', choices=('adds', 'discrete', 'none'),
                    help='symmetric objects: ADD-S (paper text), ADD minimised over the discrete '
                         'symmetries of Table I, or plain ADD')
    ap.add_argument('--tol', type=float, default=3.0, help='PASS if |CDR-paper| <= tol (percentage points)')
    a = ap.parse_args()
    t0 = time.time()
    objs = list(DIAMETER) if a.objects == 'all' else a.objects.split(',')
    for o in [o for o in objs if not os.path.isdir(os.path.join(a.data, 'ROBI', o))]:
        print(f'[eval] no data for {o}, skipped'); objs.remove(o)
    cells = [(a.data, s_, o, m, a.sym) for s_ in a.sensors.split(',') for o in objs for m in METHODS]
    res = [None] * len(cells)
    with Pool(a.jobs) as pool:  # largest models first, progress on stderr
        order = sorted(range(len(cells)), key=lambda k: -os.path.getsize(
            os.path.join(a.data, 'models', cells[k][2] + '.stl')))
        for n, (k, r) in enumerate(pool.imap_unordered(run_cell_k, [(k, cells[k]) for k in order])):
            res[k] = r
            print(f'[eval] {n + 1}/{len(cells)} done: {cells[k][1]} {cells[k][2]} {cells[k][3]} ' +
                  (f"{r['correct']}/{r['gt']} CDR {r['cdr']:.1f}" if r else 'no data') + f' ({time.time() - t0:.0f} s)', file=sys.stderr, flush=True)
    rows, ok_all = [], True
    print(f'[eval] symmetric objects scored with: {a.sym}')
    print(f"{'sensor':<10}{'object':<16}{'method':<8}{'views':>6}{'GT(v>0.6)':>10}{'correct':>8}{'CDR%':>7}{'paper%':>8}")
    for (_, sensor, obj, m, _), r in zip(cells, res):
        if r is None or r['views'] == 0:
            print(f'{sensor:<10}{obj:<16}{m:<8}  (no results / data)'); continue
        p = PAPER[sensor][obj][METHODS.index(m)]
        ok = abs(r['cdr'] - p) <= a.tol
        ok_all &= ok
        rows.append((sensor, obj, m, r['cdr'], p))
        print(f"{sensor:<10}{obj:<16}{m:<8}{r['views']:>6}{r['gt']:>10}{r['correct']:>8}{r['cdr']:>7.1f}{p:>8.1f}"
              f"{'' if ok else '  <-- differs'}" + (f"  (missing {r['missing']})" if r['missing'] else ''))
    if rows:
        d = np.array([abs(r[3] - r[4]) for r in rows])
        print(f'[eval] {len(rows)} (sensor, object, method) cells; mean |CDR - paper| = {d.mean():.1f} pp, '
              f'max = {d.max():.1f} pp; {sum(abs(r[3]-r[4]) <= a.tol for r in rows)}/{len(rows)} within {a.tol} pp; '
              f'{time.time()-t0:.0f} s')
    print('[demo] RESULT:', 'PASS' if rows and ok_all else 'FAIL')
    sys.exit(0 if rows and ok_all else 1)
