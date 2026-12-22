#!/usr/bin/env python3
"""Daily link health check for the channel-files catalog.

Checks every catalog item that has a sha256: downloads it, compares size and
sha256 with the recorded values, and prints a report. Exit code 1 when any item
is broken so a scheduled run can notice.

Usage:  python3 scripts/check_links.py [--groups id1,id2] [--limit N] [--json out.json]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor

ROOT = pathlib.Path(__file__).resolve().parents[1]
UA = {'User-Agent': 'malafat-alqanawat-linkcheck/1.0'}


def load_items(groups=None):
    items = []
    for p in sorted((ROOT / 'softs' / 'groups').glob('*.json')):
        d = json.loads(p.read_text(encoding='utf-8'))
        if groups and d.get('id') not in groups:
            continue
        for it in d.get('items', []):
            url = it.get('dl') or it.get('link')
            if not url or not it.get('sha256'):
                continue
            items.append({
                'group': d.get('id'),
                'title': it.get('title'),
                'url': url,
                'size': it.get('size'),
                'sha256': it.get('sha256'),
                'host': it.get('host'),
            })
    return items


def check(item):
    try:
        req = urllib.request.Request(item['url'], headers=UA)
        with urllib.request.urlopen(req, timeout=120) as r:
            data = r.read()
    except Exception as e:
        return dict(item, status='broken', detail=str(e)[:120])
    sha = hashlib.sha256(data).hexdigest()
    if item['size'] and len(data) != item['size']:
        return dict(item, status='size_mismatch', detail='%d != %d' % (len(data), item['size']))
    if sha != item['sha256']:
        return dict(item, status='sha_mismatch', detail='%s != %s' % (sha[:16], item['sha256'][:16]))
    return dict(item, status='ok', detail='')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--groups', default='')
    ap.add_argument('--limit', type=int, default=0)
    ap.add_argument('--json', default='')
    ap.add_argument('--workers', type=int, default=8)
    args = ap.parse_args()
    groups = [g for g in args.groups.split(',') if g] or None
    items = load_items(groups)
    if args.limit:
        items = items[:args.limit]
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        results = list(ex.map(check, items))
    bad = [r for r in results if r['status'] != 'ok']
    print('checked %d items, ok %d, problems %d' % (len(results), len(results) - len(bad), len(bad)))
    for r in bad:
        print('  %-14s %-22s %s | %s' % (r['status'], (r['group'] or '')[:22], (r['title'] or '')[:55], r['detail']))
    if args.json:
        pathlib.Path(args.json).write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding='utf-8')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
