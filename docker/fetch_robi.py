#!/usr/bin/env python3
"""Fetch a small subset of the public ROBI dataset without downloading the 3.6 GB
per-object zips: the zips on Google Drive are read through HTTP range requests and
only the members we need are extracted.

  fetch_robi.py --out /data [--objects Zigzag,Gear] [--sample-views 3]

Downloads (all public links from https://www.trailab.utias.utoronto.ca/robi and the
ROBI_Toolkit README; no login needed):
  * Baseline_results.zip (174 MB, raw PPF/Line2D/AAE estimates)  -> <out>/Baseline_results
  * _CAD_models.zip (1.2 MB)                                     -> <out>/models
  * per object: all GT_world2obj.json, list.txt and per-view camera-pose .json
    (Ensenso LEFT, RealSense Color and Depth; they carry the per-object visibility
    scores), plus the images of the first
    --sample-views views of the first Ensenso scene and the first RealSense scene
    (to exercise the read_*_imgs.py readers)                    -> <out>/ROBI/<obj>/...
"""
import argparse, io, os, zipfile, urllib.request, concurrent.futures as cf, re

OBJ_IDS = {
    'Zigzag': '1lc2yNZo2W8cnd8oUe6Vb5cdUnR1t8YTK',
    'Chrome_screw': '1qqG0KVW6_Upxc95Wuk9HecR0JrxGZSd4',
    'Gear': '1qWcz7AD_9JwwFGskUfDFUirw0KOiGJ75',
    'Eye_bolt': '1LCUF0xis1PtsU6TRZPuqtS_r0om0VMUh',
    'Tube_fitting': '17HwGES3oqTo4ASOwoFxX4Xz6rdLI0RJt',
    'DIN_connector': '1NfHuroh76xL3AuvZOGCDR89RlNufsj9b',
    'DSub_connector': '1O914_sp1fnTQ8iN1bj0x_H--ZBhFf7OC',
}
BASELINE_ID = '1Ru3fmcYFBGOufGUp2jCkFaQgLCv7spIh'
CAD_ID = '1WkL4DHY-HpwsOIJ3f0Ef4EZg2V4fLpT2'
UA = {'User-Agent': 'Mozilla/5.0'}


def gdrive_url(fid):
    return f'https://drive.usercontent.google.com/download?id={fid}&export=download&confirm=t'


def get(url, rng=None, tries=5):
    h = dict(UA)
    if rng:
        h['Range'] = 'bytes=%d-%d' % rng
    for t in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=120) as r:  # nosec B310
                return r.read(), r
        except Exception:  # transient Drive errors
            if t == tries - 1:
                raise
            import time; time.sleep(2 * (t + 1))


class HttpFile(io.RawIOBase):
    """Seekable read-only file over HTTP range requests."""
    def __init__(self, url):
        d, r = get(url, (0, 0))
        self.size = int(r.headers['Content-Range'].split('/')[1])
        self.url = r.geturl(); self.pos = 0
    def seekable(self): return True
    def readable(self): return True
    def tell(self): return self.pos
    def seek(self, o, w=0):
        self.pos = o if w == 0 else (self.pos + o if w == 1 else self.size + o); return self.pos
    def readinto(self, b):
        n = min(len(b), self.size - self.pos)
        if n <= 0: return 0
        d, _ = get(self.url, (self.pos, self.pos + n - 1))
        b[:len(d)] = d; self.pos += len(d); return len(d)


def read_member(url, info):
    # local header (30 bytes + name + extra) followed by data
    hdr, _ = get(url, (info.header_offset, info.header_offset + 29))
    n, e = int.from_bytes(hdr[26:28], 'little'), int.from_bytes(hdr[28:30], 'little')
    start = info.header_offset + 30 + n + e
    data, _ = get(url, (start, start + info.compress_size - 1)) if info.compress_size else (b'', None)
    if info.compress_type == zipfile.ZIP_DEFLATED:
        import zlib; data = zlib.decompress(data, -15)
    elif info.compress_type != zipfile.ZIP_STORED:
        raise RuntimeError('unsupported compression %d' % info.compress_type)
    return data


def download_zip(fid, out_dir, name):
    os.makedirs(out_dir, exist_ok=True)
    zpath = os.path.join(out_dir, name)
    if not os.path.exists(zpath):
        print('[fetch] downloading', name, flush=True)
        data, _ = get(gdrive_url(fid))
        open(zpath, 'wb').write(data)
    zipfile.ZipFile(zpath).extractall(out_dir)
    os.remove(zpath)


def wanted(name, sample):
    if name.endswith('/') or name.endswith('Thumbs.db') or '/GT_Depth' in name:
        return False
    if name.endswith('GT_world2obj.json') or name.endswith('list.txt'):
        return True
    if name.endswith('.json') and ('/RealSense/Depth/' in name or '/Stereo/LEFT_' in name or '/Color/' in name):
        return True
    return name in sample


def fetch_object(obj, out, n_sample, workers):
    url = gdrive_url(OBJ_IDS[obj])
    hf = HttpFile(url)
    z = zipfile.ZipFile(io.BufferedReader(hf, buffer_size=1 << 20))
    url = hf.url
    infos = z.infolist()
    names = {i.filename for i in infos}
    # sample images: first views of the first Ensenso scene and first RealSense scene
    sample = set()
    for sensor in ('Ensenso', 'RealSense'):
        scenes = sorted({re.match(r'[^/]+/Scene_(\d+)/', n).group(1) for n in names
                         if re.match(r'[^/]+/Scene_\d+/%s/list.txt$' % sensor, n)}, key=int)
        if not scenes: continue
        sc = scenes[0]
        lst = read_member(url, z.getinfo(f'{obj}/Scene_{sc}/{sensor}/list.txt')).decode().split()
        for v in lst[:n_sample]:
            for sub, pre, ext in (('Depth', 'DEPTH', 'png'), ('Stereo', 'LEFT', 'bmp'), ('Stereo', 'RIGHT', 'bmp'),
                                  ('StereoPattern', 'LEFT', 'bmp'), ('StereoPattern', 'RIGHT', 'bmp'),
                                  ('Color', 'RGB', 'bmp'), ('Stereo', 'RIGHT', 'json'), ('Depth', 'DEPTH', 'json'),
                                  ('StereoPattern', 'LEFT', 'json'), ('StereoPattern', 'RIGHT', 'json')):
                m = f'{obj}/Scene_{sc}/{sensor}/{sub}/{pre}_{v}.{ext}'
                if m in names: sample.add(m)
        sample.add(f'SAMPLE:{sensor}:{sc}:' + ','.join(lst[:n_sample]))
    todo = [i for i in infos if wanted(i.filename, sample)]
    todo = [i for i in todo if not os.path.exists(os.path.join(out, i.filename))]
    print(f'[fetch] {obj}: {len(infos)} zip members, extracting {len(todo)}', flush=True)

    def job(i):
        p = os.path.join(out, i.filename)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        d = read_member(url, i)
        open(p + '.part', 'wb').write(d); os.replace(p + '.part', p)
        return len(d)
    tot = 0
    with cf.ThreadPoolExecutor(workers) as ex:
        for k, n in enumerate(ex.map(job, todo)):
            tot += n
            if (k + 1) % 500 == 0: print(f'[fetch]   {k+1}/{len(todo)}', flush=True)
    with open(os.path.join(out, obj, 'SAMPLE_VIEWS.txt'), 'w') as f:
        f.write('\n'.join(s for s in sample if s.startswith('SAMPLE:')) + '\n')
    print(f'[fetch] {obj}: {tot/1e6:.1f} MB extracted', flush=True)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default='/data')
    ap.add_argument('--objects', default='Zigzag')
    ap.add_argument('--sample-views', type=int, default=3)
    ap.add_argument('--workers', type=int, default=8)
    a = ap.parse_args()
    if not os.path.isdir(os.path.join(a.out, 'Baseline_results')):
        download_zip(BASELINE_ID, a.out, 'Baseline_results.zip')
    if not os.path.isdir(os.path.join(a.out, 'models')):
        download_zip(CAD_ID, a.out, '_CAD_models.zip')
        os.rename(os.path.join(a.out, '_CAD_models'), os.path.join(a.out, 'models'))
    objs = list(OBJ_IDS) if a.objects == 'all' else a.objects.split(',')
    for o in objs:
        fetch_object(o, os.path.join(a.out, 'ROBI'), a.sample_views, a.workers)
