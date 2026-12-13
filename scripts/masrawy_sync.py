#!/usr/bin/env python3
"""Read Masrawy Sat forum f=460 listing pages and build/merge a catalog into softs/manifest.json.

Guests can read thread lists and post text; attachments need a login, so catalog entries
point at the thread page (type=thread) instead of attachment.php.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
import random
import re
import sys
import time
import urllib.error
import urllib.request

BASE = 'https://masrawysat.com/vb/'
FORUM_ID = '460'
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36')

GROUP_RULES = [
    ('masrawy-channel-files', 'ملفات قنوات صن بلص — مصراوي سات',
     ['ملف قنوات', 'ملفات قنوات', 'قنوات عربى', 'قنوات عربي', 'نايل سات', 'متحرك']),
    ('masrawy-softs', 'سوفتات صن بلص — مصراوي سات',
     ['سوفت', 'تحويل', 'تحديث', 'اكستريم', 'هايبر', 'hyper', 'extreme']),
    ('masrawy-flash', 'فلاشات ودامب صن بلص — مصراوي سات',
     ['فلاشة', 'فلاشات', 'دامب', 'dump', 'بنك']),
    ('masrawy-tools', 'أدوات وبرامج وشرح — مصراوي سات',
     ['برنامج', 'أدوات', 'ادوات', 'شرح', 'طريقة', 'tool', 'لودر', 'loader', 'ريموت']),
]

DEVICE_RE = re.compile(r'(1506\s*[A-Za-z]{0,4}|1512|2507[A-Za-z]?|2517[A-Za-z]?|hsp|كومبو|combo|8\s*ميجا|4\s*ميجا|16\s*ميجا)', re.I)


def fetch(url: str, timeout: int = 40, tries: int = 3) -> str:
    last = None
    for attempt in range(tries):
        req = urllib.request.Request(url, headers={
            'User-Agent': UA,
            'Accept': 'text/html,application/xhtml+xml',
            'Accept-Language': 'ar,en;q=0.8',
            'Referer': BASE,
        })
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode('windows-1256', errors='replace')
        except urllib.error.HTTPError as exc:
            last = f'HTTP {exc.code}'
            if exc.code in (403, 429, 503):
                time.sleep(5 * (attempt + 1))
                continue
            raise
        except Exception as exc:  # noqa: BLE001
            last = str(exc)
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(f'fetch failed for {url}: {last}')


def strip_tags(text: str) -> str:
    text = re.sub(r'<[^>]+>', '', text)
    text = text.replace('&amp;', '&').replace('&quot;', '"').replace('&#039;', "'")
    text = text.replace('&lt;', '<').replace('&gt;', '>').replace('&nbsp;', ' ')
    return re.sub(r'\s+', ' ', text).strip()


def resolve_date(text: str, today: dt.date) -> str | None:
    text = strip_tags(text)
    m = re.search(r'(\d{4})/(\d{1,2})/(\d{1,2})', text)
    if m:
        y, mo, d = (int(x) for x in m.groups())
        try:
            return dt.date(y, mo, d).isoformat()
        except ValueError:
            return None
    if 'اليوم' in text:
        return today.isoformat()
    if 'أمس' in text or 'امس' in text:
        return (today - dt.timedelta(days=1)).isoformat()
    m = re.search(r'قبل\s+(\d+)\s*(يوم|أيام|ايام)', text)
    if m:
        return (today - dt.timedelta(days=int(m.group(1)))).isoformat()
    if 'قبل' in text and ('أسبوع' in text or 'اسبوع' in text):
        return (today - dt.timedelta(days=7)).isoformat()
    return None


ROW_RE = re.compile(r'<tr[^>]*>(?:(?!</tr>).)*?td_threadtitle_(\d+)(?:(?!</tr>).)*?</tr>', re.S)


def parse_listing(html: str, today: dt.date) -> list[dict]:
    out = []
    body = html[html.find('threadbits_forum_'):]
    for m in ROW_RE.finditer(body):
        row = m.group(0)
        tid = m.group(1)
        title_m = re.search(r'id="thread_title_%s"[^>]*>(.*?)</a>' % tid, row, re.S)
        if not title_m:
            continue
        title = strip_tags(title_m.group(1))
        sticky = 'sticky.gif' in row
        if not title:
            continue
        stats = re.search(r'title="ردود:\s*([\d,]+),\s*مشاهدات:\s*([\d,]+)"', row)
        author = ''
        author_m = re.search(r"onclick=\"window\.open\('/member/[^']*'[^>]*>(.*?)<br", row, re.S)
        if author_m:
            author = strip_tags(author_m.group(1))
        date_text = ''
        cells = re.findall(r'<td class="alt2"[^>]*>(.*?)</td>', row, re.S)
        for cell in cells:
            if 'بواسطة' in cell:
                date_text = cell
                break
        out.append({
            'thread_id': tid,
            'title': title,
            'sticky': sticky,
            'author': author,
            'replies': int(stats.group(1).replace(',', '')) if stats else None,
            'views': int(stats.group(2).replace(',', '')) if stats else None,
            'date': resolve_date(date_text, today),
            'date_raw': strip_tags(date_text)[:60],
            'url': f'{BASE}showthread.php?t={tid}',
        })
    return out


TATWEEL = '\u0640'
DIACRITICS = ''.join(chr(c) for c in range(0x064B, 0x0653))


def norm_ar(text: str) -> str:
    t = text.replace(TATWEEL, '')
    for ch in DIACRITICS:
        t = t.replace(ch, '')
    t = re.sub('[\u0623\u0625\u0622]', '\u0627', t)
    t = t.replace('\u0649', '\u064a').replace('\u0629', '\u0647')
    t = re.sub('\s+', ' ', t)
    return t.lower()


def classify(title: str) -> str:
    t = norm_ar(title)
    if 'قنوات' in t or 'قناه' in t:
        return 'masrawy-channel-files'
    if 'سوفت' in t or 'تحويل' in t or 'تحديث' in t:
        return 'masrawy-softs'
    if 'فلاش' in t or 'دامب' in t or 'dump' in t:
        return 'masrawy-flash'
    if any(w in t for w in ['برنامج', 'ادوات', 'شرح', 'طريقه', 'ريموت', 'loader', 'tool']):
        return 'masrawy-tools'
    return 'masrawy-other'


def device_of(title: str) -> str:
    hits = []
    for m in DEVICE_RE.finditer(norm_ar(title)):
        val = re.sub(r'\s+', ' ', m.group(1)).strip()
        if val and val not in hits:
            hits.append(val)
    return ' / '.join(hits)


def crawl(pages: int, delay: float, today: dt.date) -> tuple[list[dict], list[str]]:
    threads: list[dict] = []
    errors: list[str] = []
    seen = set()
    for page in range(1, pages + 1):
        url = f'{BASE}forumdisplay.php?f={FORUM_ID}&order=desc&page={page}'
        try:
            html = fetch(url)
        except Exception as exc:  # noqa: BLE001
            errors.append(f'page {page}: {exc}')
            continue
        rows = parse_listing(html, today)
        added = 0
        for row in rows:
            if row['thread_id'] in seen:
                continue
            seen.add(row['thread_id'])
            threads.append(row)
            added += 1
        print(f'page {page}: {len(rows)} rows, {added} new', flush=True)
        if page < pages:
            time.sleep(delay + random.random())
    return threads, errors


def merge_into_manifest(manifest: dict, threads: list[dict]) -> int:
    groups = {g['id']: g for g in manifest.setdefault('groups', [])}
    known = {item.get('source_id') for g in manifest['groups'] for item in g.get('files', []) if item.get('source_id')}
    added = 0
    for th in threads:
        sid = 'masrawy:t' + th['thread_id']
        if sid in known:
            continue
        gid = classify(th['title'])
        group = groups.get(gid)
        if group is None:
            name = next((n for i, n, _ in GROUP_RULES if i == gid), 'مواضيع أخرى — مصراوي سات')
            group = {'id': gid, 'name': name, 'count': 0, 'files': []}
            manifest['groups'].append(group)
            groups[gid] = group
        dev = device_of(th['title'])
        label = 'موضوع على مصراوي سات'
        if th.get('date'):
            label += f" — {th['date']}"
        group['files'].append({
            'name': th['title'],
            'slug': 'masrawy-t' + th['thread_id'],
            'size': 0,
            'size_label': label,
            'url': th['url'],
            'open_external': True,
            'type': 'thread',
            'thread_id': th['thread_id'],
            'date': th.get('date'),
            'device': dev,
            'source_id': sid,
        })
        known.add(sid)
        added += 1
    for g in manifest['groups']:
        g['count'] = len(g.get('files') or [])
    manifest['total_files'] = sum(g['count'] for g in manifest['groups'])
    manifest['total_bytes'] = sum(int(item.get('size') or 0) for g in manifest['groups'] for item in g['files'])
    if added:
        manifest['updated_at'] = dt.date.today().isoformat()
    return added



BASE_CDN = 'https://cdn.jsdelivr.net/gh/mohamed217218/malafat-alqanawat-app@main/softs/'


def write_split(manifest: dict, root: pathlib.Path) -> tuple[int, int]:
    """Write softs/index.json + softs/groups/<id>.json under root. Returns (group files, index bytes)."""
    softs = root / 'softs'
    groups_dir = softs / 'groups'
    groups_dir.mkdir(parents=True, exist_ok=True)
    index = {
        'version': manifest.get('version', 1),
        'updated_at': manifest.get('updated_at'),
        'total_files': manifest['total_files'],
        'total_bytes': manifest['total_bytes'],
        'note': 'فهرس مجموعات السوفتات. كل مجموعة في ملفها: groups/<id>.json',
        'groups': [],
    }
    for group in manifest['groups']:
        rel = f"groups/{group['id']}.json"
        payload = {'id': group['id'], 'name': group['name'], 'count': group['count'], 'files': group['files']}
        path = softs / rel
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
        index['groups'].append({
            'id': group['id'],
            'name': group['name'],
            'count': group['count'],
            'file': rel,
            'url': BASE_CDN + rel,
            'size_bytes': path.stat().st_size,
        })
    index_path = softs / 'index.json'
    index_path.write_text(json.dumps(index, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return len(index['groups']), index_path.stat().st_size


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--pages', type=int, default=30)
    ap.add_argument('--delay', type=float, default=1.5)
    ap.add_argument('--manifest', type=pathlib.Path)
    ap.add_argument('--catalog', type=pathlib.Path, default=pathlib.Path('/tmp/masrawy_catalog.json'))
    ap.add_argument('--merge', action='store_true', help='merge threads into --manifest and write it')
    ap.add_argument('--split-root', type=pathlib.Path, help='repo root: also write softs/index.json + softs/groups/<id>.json')
    ap.add_argument('--no-manifest-write', action='store_true', help='with --split-root, leave softs/manifest.json untouched')
    ap.add_argument('--out', type=pathlib.Path, help='where to write the merged manifest')
    args = ap.parse_args()

    today = dt.date.today()
    threads, errors = crawl(args.pages, args.delay, today)
    args.catalog.write_text(json.dumps({'generated_at': dt.datetime.now().isoformat(timespec='seconds'),
                                        'forum': FORUM_ID, 'pages': args.pages,
                                        'count': len(threads), 'errors': errors,
                                        'threads': threads}, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'crawled {len(threads)} threads, {len(errors)} page errors')
    if args.merge and args.manifest:
        manifest = json.loads(args.manifest.read_text(encoding='utf-8'))
        added = merge_into_manifest(manifest, threads)
        if args.split_root:
            ngroups, ibytes = write_split(manifest, args.split_root)
            print(f'split: wrote {ngroups} group files + index.json ({ibytes} bytes) under {args.split_root}/softs')
        if not args.no_manifest_write:
            out = args.out or args.manifest
            out.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            print(f'merged {added} new items -> {out} (total_files={manifest["total_files"]}, groups={len(manifest["groups"])})')
        else:
            print(f'merged {added} new items; manifest.json left untouched (total_files={manifest["total_files"]}, groups={len(manifest["groups"])})')
    if errors:
        print('ERRORS:')
        for e in errors:
            print(' -', e)
    return 0


if __name__ == '__main__':
    sys.exit(main())
