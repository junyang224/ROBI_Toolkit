#!/usr/bin/env python3
"""Fetch a small subset of a ROBI object archive without downloading it whole.

The ROBI real-scene archives on Google Drive are ~3.7 GB per object. Drive
serves them with HTTP range support, so this script reads only the zip
central directory and the members that match the requested scene/views.

Usage:
  fetch_robi_subset.py --object Zigzag --scene 5 --views 3 --out <data>/ROBI
  fetch_robi_subset.py --list --object Zigzag
"""
import argparse
import io
import os
import shutil
import sys
import urllib.request
import zipfile

# Google Drive file IDs of the real-scene archives, from
# https://www.trailab.utias.utoronto.ca/robi
DRIVE_IDS = {
    'Zigzag': '1lc2yNZo2W8cnd8oUe6Vb5cdUnR1t8YTK',
    'Chrome_screw': '1qqG0KVW6_Upxc95Wuk9HecR0JrxGZSd4',
    'Gear': '1qWcz7AD_9JwwFGskUfDFUirw0KOiGJ75',
    'Eye_bolt': '1LCUF0xis1PtsU6TRZPuqtS_r0om0VMUh',
    'Tube_fitting': '17HwGES3oqTo4ASOwoFxX4Xz6rdLI0RJt',
    'DIN_connector': '1NfHuroh76xL3AuvZOGCDR89RlNufsj9b',
    'DSub_connector': '1O914_sp1fnTQ8iN1bj0x_H--ZBhFf7OC',
}
BASELINES_ID = '1Ru3fmcYFBGOufGUp2jCkFaQgLCv7spIh'  # Baseline_results.zip (174 MB), from README
URL = 'https://drive.usercontent.google.com/download?id={}&export=download&confirm=t'
UA = {'User-Agent': 'Mozilla/5.0'}


class HttpRangeFile(io.RawIOBase):
    """Seekable read-only file over HTTP range requests, with a block cache."""

    BLOCK = 1 << 20

    def __init__(self, url):
        super().__init__()
        self.url = url
        self.pos = 0
        self.cache = {}
        self.bytes_fetched = 0
        req = urllib.request.Request(url, headers=dict(UA, Range='bytes=0-0'))
        with urllib.request.urlopen(req, timeout=60) as r:  # nosec B310
            crange = r.headers.get('Content-Range', '')
            if r.status != 206 or '/' not in crange:
                raise RuntimeError('server does not support range requests: %s' % crange)
            self.size = int(crange.rsplit('/', 1)[1])

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=io.SEEK_SET):
        if whence == io.SEEK_SET:
            self.pos = offset
        elif whence == io.SEEK_CUR:
            self.pos += offset
        else:
            self.pos = self.size + offset
        return self.pos

    def _block(self, idx):
        if idx not in self.cache:
            start = idx * self.BLOCK
            end = min(start + self.BLOCK, self.size) - 1
            req = urllib.request.Request(self.url, headers=dict(UA, Range='bytes=%d-%d' % (start, end)))
            with urllib.request.urlopen(req, timeout=120) as r:  # nosec B310
                data = r.read()
            self.bytes_fetched += len(data)
            if len(self.cache) > 64:
                self.cache.clear()
            self.cache[idx] = data
        return self.cache[idx]

    def read(self, n=-1):
        if n is None or n < 0:
            n = self.size - self.pos
        n = max(0, min(n, self.size - self.pos))
        out = bytearray()
        while n > 0:
            idx, off = divmod(self.pos, self.BLOCK)
            chunk = self._block(idx)[off:off + n]
            out += chunk
            self.pos += len(chunk)
            n -= len(chunk)
        return bytes(out)

    def readinto(self, b):
        data = self.read(len(b))
        b[:len(data)] = data
        return len(data)


def fetch_baselines(args, views):
    remote = HttpRangeFile(URL.format(BASELINES_ID))
    zf = zipfile.ZipFile(io.BufferedReader(remote, buffer_size=1 << 16))
    count = 0
    for name in zf.namelist():
        parts = name.split('/')
        # Baseline_results/<sensor>/<object>/<method>/Scene<id>/view_<v>.json
        if (len(parts) == 6 and parts[1] == args.sensor and parts[2] == args.object
                and parts[4] == 'Scene%d' % args.scene and parts[5][:-5] in views):
            dest = os.path.join(args.baselines, *parts[1:])
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with zf.open(name) as src, open(dest, 'wb') as dst:
                shutil.copyfileobj(src, dst)
            count += 1
    print('[fetch] baseline results: %d files to %s; transferred %.1f MB' % (
        count, args.baselines, remote.bytes_fetched / 1e6))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--object', default='Zigzag', choices=sorted(DRIVE_IDS))
    ap.add_argument('--scene', type=int, default=5)
    ap.add_argument('--sensor', default='Ensenso', choices=['Ensenso', 'RealSense'])
    ap.add_argument('--views', type=int, default=3, help='number of views to fetch (from list.txt)')
    ap.add_argument('--out', default=os.environ.get('ROBI_DATA', 'ROBI'))
    ap.add_argument('--baselines', default=os.environ.get('ROBI_RESULTS', ''),
                    help='also fetch the PPF/Line2D/AAE results for these views into this folder')
    ap.add_argument('--list', action='store_true', help='only list the archive members')
    args = ap.parse_args()

    marker = os.path.join(args.out, args.object, 'Scene_%d' % args.scene, args.sensor, 'FETCHED_VIEWS.txt')
    if not args.list and os.path.exists(marker):
        print('[fetch] %s Scene_%d already fetched (%s)' % (args.object, args.scene, marker))
        return 0
    remote = HttpRangeFile(URL.format(DRIVE_IDS[args.object]))
    print('[fetch] archive %s: %.2f GB' % (args.object, remote.size / 1e9))
    zf = zipfile.ZipFile(io.BufferedReader(remote, buffer_size=1 << 16))
    names = zf.namelist()
    if args.list:
        for name in names:
            print(name)
        return 0

    scene_dir = '%s/Scene_%d/' % (args.object, args.scene)
    # Archive members may sit under a top-level folder; locate the scene prefix.
    prefix = None
    for name in names:
        i = name.find(scene_dir)
        if i >= 0:
            prefix = name[:i]
            break
    if prefix is None:
        print('[fetch] scene not found in archive: %s' % scene_dir, file=sys.stderr)
        return 1
    base = prefix + scene_dir
    list_name = base + args.sensor + '/list.txt'
    views = zf.read(list_name).decode().split()[:args.views]
    print('[fetch] views:', ' '.join(views))

    wanted = {base + 'GT_world2obj.json', list_name}
    for name in names:
        if not name.startswith(base):
            continue
        stem = os.path.splitext(os.path.basename(name))[0]
        for view in views:
            if (stem == view or stem.endswith('_' + view)) and ('/' + args.sensor + '/' in name or '/GT_Depth' in name):
                wanted.add(name)
    total = 0
    for name in sorted(wanted):
        rel = name[len(prefix):]
        dest = os.path.join(args.out, rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with zf.open(name) as src, open(dest + '.part', 'wb') as dst:
            shutil.copyfileobj(src, dst)
        os.replace(dest + '.part', dest)
        total += os.path.getsize(dest)
    # Record which views have images; list.txt itself stays the full view list.
    with open(marker, 'w') as f:
        f.write('\n'.join(views) + '\n')
    if args.baselines:
        fetch_baselines(args, views)
    print('[fetch] wrote %d files (%.1f MB) to %s; transferred %.1f MB' % (
        len(wanted), total / 1e6, args.out, remote.bytes_fetched / 1e6))
    return 0


if __name__ == '__main__':
    sys.exit(main())
