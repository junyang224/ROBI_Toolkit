#!/usr/bin/env python3
"""Run the unmodified toolkit scripts (read_scene_imgs.py, read_pattern_imgs.py,
eval_baselines.py) on the fetched subset. Their configuration block (data_path, obj,
sensor, scene ids, viewpoint) is hard-coded at the top of each script, so we exec a
copy with those assignments replaced (the tracked files are not touched), and point
list.txt at the views whose images were downloaded."""
import argparse, os, re, sys, shutil, subprocess, tempfile
T = os.environ.get('ROBI_TOOLKIT', '/opt/ROBI_Toolkit')


# upstream bug: disparity is a float, and numpy >= 1.12 refuses float indices
# (IndexError in read_pattern_imgs.py); round it in the executed copy
FIXES = {'read_pattern_imgs.py': [('pix_right_x = pix_left_x + disparity',
                                   'pix_right_x = int(round(pix_left_x + disparity))')]}


def run(script, subs, extra=''):
    src = open(os.path.join(T, script)).read()
    for old, new in FIXES.get(script, []):
        assert old in src; src = src.replace(old, new)
    for var, val in subs.items():
        src, n = re.subn(r'^%s = .*$' % var, '%s = %r' % (var, val), src, count=1, flags=re.M)
        assert n == 1, (script, var)
    src += '\n' + extra
    d = tempfile.mkdtemp()
    p = os.path.join(d, script)
    open(p, 'w').write(src)
    r = subprocess.run([sys.executable, p], cwd=T, env=dict(os.environ, PYTHONPATH=T),
                       capture_output=True, text=True)
    out = (r.stdout + r.stderr).strip().splitlines()
    print(f'[readers] {script} {subs} -> exit {r.returncode}')
    for l in out[:8] + (['...'] + out[-4:] if len(out) > 12 else out[8:]):
        print('    ' + l)
    return r.returncode


ap = argparse.ArgumentParser()
ap.add_argument('--data', default='/data')
ap.add_argument('--objects', default='Zigzag')
a = ap.parse_args()
robi = os.path.join(a.data, 'ROBI') + '/'
objs = sorted(os.listdir(robi)) if a.objects == 'all' else a.objects.split(',')
fails = 0
for obj in objs:
    for line in open(os.path.join(robi, obj, 'SAMPLE_VIEWS.txt')).read().split():
        _, sensor, sc, views = line.split(':')
        sc = int(sc); views = views.split(',')
        # the readers iterate list.txt; temporarily restrict it to the downloaded views
        lst = os.path.join(robi, obj, f'Scene_{sc}', sensor, 'list.txt')
        shutil.copy(lst, lst + '.full')
        try:
            open(lst, 'w').write('\n'.join(views) + '\n')
            chk = ("print('[check] last view', view, 'depth', depth_img.shape, 'min/max mm', "
                   "float(depth_img[depth_img>0].min()), float(depth_img.max()), 'gt objects', len(all_gt_poses))\n")
            if sensor == 'Ensenso':
                chk += "print('[check] stereo', left_img.shape, right_img.shape, 'cam pose loaded:', len(left_camPose) > 0)\n"
            else:
                chk += "print('[check] rgb', RGB_img.shape, 'cam pose loaded:', len(RGB_camPose) > 0)\n"
            fails += run('read_scene_imgs.py', dict(data_path=robi, obj=obj, sensor=sensor, scene_ids=[sc]), chk) != 0
            fails += run('read_pattern_imgs.py', dict(data_path=robi, obj=obj, sensor=sensor, scene_ids=[sc]),
                         "print('[check] disparity', disparity_map.shape, 'pattern', left_pattern_img.shape, "
                         "'example correspondence', (pix_left_x, pix_y), '->', (pix_right_x if disparity else None, pix_y))\n") != 0
        finally:
            shutil.move(lst + '.full', lst)
        v = int(views[0].split('_')[1])
        fails += run('eval_baselines.py', dict(data_path=robi, result_path=os.path.join(a.data, 'Baseline_results') + '/',
                                               obj=obj, sensor=sensor, method='PPF', scene_id=sc, viewpoint=v)) != 0
print('[readers] failures:', fails)
# note: inout.load_camPose_info() uses a single json.load(), but the released per-view
# JSON files hold several JSON lines (cam_pose + visibility scores), so it returns []
# ("cam pose loaded: False" above); eval_cdr.py parses those files line by line.
