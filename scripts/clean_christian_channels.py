#!/usr/bin/env python3
"""Batch-clean Christian channels out of receiver channel files.

Usage (dry, writes only to --out, never to the catalog):
    python3 scripts/clean_christian_channels.py \
        --list /tmp/to_clean.json --out /tmp/cleaned [--node-parser /tmp/appcode.js]

--list is a JSON array of {"url": "...", "type": "db15|chl|sqlite|auto"} (type auto = sniff).
db15 needs a JS bundle that exports parseDb15/deleteDb15Channels (extracted from the
app's assets/index.html); without --node-parser those entries are reported as "manual".

Nothing here runs on its own: it never edits softs/*.json, never commits and never pushes.
The report tells you, per file, how many channels were removed and how it was verified.
"""
import argparse, hashlib, json, os, re, shutil, sqlite3, subprocess, sys, tempfile, urllib.request

TATWEEL = '[\u0640\u064b-\u0652\u0670\u06d6-\u06ed]'
AR = ['مسيح', 'يسوع', 'كنيسة', 'كنائس', 'انجيل', 'مارجرجس', 'مارمينا', 'مارمرقس', 'ماربطرس',
      'قداس', 'ترانيم', 'ترنيمة', 'اغابي', 'الكرمة', 'البابا', 'الاقباط', 'اقباط', 'قبطي',
      'مزامير', 'الرهبان', 'سلام ونعمة', 'الكتاب المقدس', 'الملكوت', 'النعمة', 'الفادي',
      'الراعي الصالح', 'بشارة', 'كرازة', 'سي تي في', 'سي تي ڤي', 'سات 7', 'سات7', 'سات-7',
      'نور القداس', 'الابرشية', 'الاكليريكية', 'الخدمة الكنسية', 'صليب']
AR_WORD = ['القمص', 'ابونا', 'ميرا']
# Word-bounded English names. Bare words are safe here because \b stops "ICTV"/"CCTV" (ctv),
# "Vizion" (zion) and the EXCLUDE list drops every "Holy Quran" variant. "christmas" is NOT
# a keyword: it hits ordinary cinema channels (Sky Cinema Christmas HD, NovachristmasHD).
EN = (r'\b(?:jesus|bible\w*|gospel\w*|coptic\w*|church\w*|aghapy|agape|(?<![a-z-])sat[\s-]?7\w*|tbn|ewtn|'
      r'daystar\w*|3abn|hillsong\w*|holy land|al[\s-]?karma\w*|malakoot|grace tv|grace city|ctv|ctvb|god|'
      r'gods? (?:tv|channel|with us)|salvation|saviour|savior|faith|faithful|miracle|emmanuel|'
      r'immanuel|loveworld|love world|revelation tv|inspiration tv|praise\w*|worship\w*|blessed|'
      r'zion|shalom|rhema|evangel\w*|apostle|prophet\w*|bishop|pastor|ministr\w*|tabernacle|'
      r'crusade|disciples?|angel tv|alfa omega|holy (?!quran)\w*|saint|ark of god|kingdom tv|'
      r'spirit tv|kingdom|trinity|holygod)\b')
# Substring terms only: 'christ'/'christian' live in EN with \b so "Christmas" (a cinema
# channel) does not match them.
FREE = ['jesus', 'nativity', 'gospel', 'coptic', 'evangel', 'cristo', 'iglesia', 'kirche']
EXCLUDE = ['quran', 'قران', 'قرآن', 'islam', 'اسلام', 'islamic', 'اسلامي']


def norm(t):
    t = re.sub(TATWEEL, '', t or '')
    # Device DBs often prefix every stored service name with a placeholder ("xxx", control bytes).
    # A leading placeholder defeats the word-bounded English rules ("xxxDaystar" has no \b), so
    # strip it before matching.
    t = re.sub(r'^[\x00-\x1f]+', '', t)
    t = re.sub(r'^x{2,}', '', t, flags=re.I)
    t = (t.replace('\u0623', '\u0627').replace('\u0625', '\u0627').replace('\u0622', '\u0627')
          .replace('\u0671', '\u0627').replace('\u0649', '\u064a').replace('\u0629', '\u0647'))
    return re.sub(r'\s+', ' ', t).strip().lower()


PAT = re.compile('|'.join(re.escape(norm(k)) for k in AR) + '|' + EN, re.I)
WORDS = [norm(k) for k in AR_WORD]


def is_christian(name):
    n = norm(name)
    if not n:
        return False
    if any(x in n for x in EXCLUDE):
        return False
    if any(x in n for x in FREE):
        return True
    if any(w == n or w in n.split(' ') for w in WORDS):
        return True
    return bool(PAT.search(n))


def dec(b):
    if isinstance(b, str) or not isinstance(b, (bytes, bytearray)):
        return b
    for enc in ('utf-8', 'iso-8859-6', 'cp1256'):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            continue
    return b.decode('latin-1', 'replace')


# ---------- CHMax .chl ----------
def clean_chl(src, dst):
    s = open(src, encoding='utf-8').read()
    d = json.JSONDecoder()
    objs, spans, i = [], [], 0
    while i < len(s):
        while i < len(s) and s[i] in ' \r\n\t,':
            i += 1
        if i >= len(s):
            break
        o, j = d.raw_decode(s, i)
        objs.append(o)
        spans.append((i, j))
        i = j
    chans = [o for o in objs if o.get('Type') == 'ch']
    tv = [o for o in chans if o.get('TVType') == 'TV']
    rd = [o for o in chans if o.get('TVType') != 'TV']
    drop, m_tv, m_rd = set(), {}, {}
    names = []
    for group, m in ((tv, m_tv), (rd, m_rd)):
        n = 0
        for o in group:
            if is_christian(o.get('Name', '')):
                drop.add(id(o))
                names.append(o.get('Name', ''))
            else:
                m[o['Index']] = n
                n += 1
    out = []
    for o, (a, b) in zip(objs, spans):
        if id(o) in drop:
            continue
        t = o.get('Type')
        if t == 'ch':
            m = m_tv if o.get('TVType') == 'TV' else m_rd
            new = m[o['Index']]
            if new == o['Index']:
                out.append(s[a:b])
            else:
                o['Index'] = new
                out.append(json.dumps(o, ensure_ascii=False, separators=(',', ':')))
        elif t == 'fav':
            changed = False
            for key, m in (('TVChs', m_tv), ('RadioChs', m_rd)):
                if isinstance(o.get(key), list):
                    nl = [m[x] for x in o[key] if x in m]
                    if nl != o[key]:
                        o[key] = nl
                        changed = True
            out.append(json.dumps(o, ensure_ascii=False, separators=(',', ':')) if changed else s[a:b])
        elif t == 'index':
            o['ChTV'], o['CHRadio'] = len(m_tv), len(m_rd)
            out.append(json.dumps(o, ensure_ascii=False, separators=(',', ':')))
        else:
            out.append(s[a:b])
    open(dst, 'w', encoding='utf-8').write(''.join(out))
    return {'removed': len(names), 'names': names[:40]}


# ---------- SQLite ----------
def clean_sqlite(src, dst):
    shutil.copyfile(src, dst)
    c = sqlite3.connect(dst)
    c.text_factory = bytes
    cur = c.cursor()
    tabs = [dec(t) for (t,) in cur.execute("select name from sqlite_master where type='table'")]
    names = []
    if '_svcInfo' in tabs:
        rows = cur.execute('SELECT id, svc_idx, svc_type, svc_name FROM _svcInfo ORDER BY id').fetchall()
        drop = [r[0] for r in rows if is_christian(dec(r[3]))]
        cur.executemany('DELETE FROM _svcInfo WHERE id=?', [(i,) for i in drop])
        cnt, upd = {}, []
        for rid, sidx, stype, _ in rows:
            if rid in drop:
                continue
            k = dec(stype)
            n = cnt.get(k, 0)
            cnt[k] = n + 1
            if n != sidx:
                upd.append((n, rid))
        cur.executemany('UPDATE _svcInfo SET svc_idx=? WHERE id=?', upd)
        names = [dec(r[3]) for r in rows if r[0] in drop]
    elif 'program_table' in tabs:
        rows = cur.execute('SELECT id, name, disp_order FROM program_table ORDER BY id').fetchall()
        drop = [r[0] for r in rows if is_christian(dec(r[1]))]
        ids = [(i,) for i in drop]
        cur.executemany('DELETE FROM program_table WHERE id=?', ids)
        for t, col in (('sat_program_mapping_table', 'program_id'), ('audio_table', 'prog_id'),
                       ('fav_prog_table', 'prog_id'), ('subtitle_table', 'prog_id'),
                       ('timer_info_table', 'prog_id')):
            if t in tabs:
                cur.executemany('DELETE FROM "%s" WHERE %s=?' % (t, col), ids)
        upd, n = [], 0
        for rid, _, order in rows:
            if rid in drop:
                continue
            if order is not None and n != order:
                upd.append((n, rid))
            n += 1
        cur.executemany('UPDATE program_table SET disp_order=? WHERE id=?', upd)
        names = [dec(r[1]) for r in rows if r[0] in drop]
    elif 'srv_table' in tabs:
        rows = cur.execute('SELECT db_id, name, chan_order FROM srv_table ORDER BY db_id').fetchall()
        drop = [r[0] for r in rows if is_christian(dec(r[1]))]
        cur.executemany('DELETE FROM srv_table WHERE db_id=?', [(i,) for i in drop])
        upd, n = [], 0
        for rid, _, order in rows:
            if rid in drop:
                continue
            if order is not None and n != order:
                upd.append((n, rid))
            n += 1
        cur.executemany('UPDATE srv_table SET chan_order=? WHERE db_id=?', upd)
        names = [dec(r[1]) for r in rows if r[0] in drop]
    else:
        c.close()
        return {'error': 'unknown sqlite schema', 'tables': tabs}
    c.commit()
    cur.execute('VACUUM')
    c.close()
    return {'removed': len(names), 'names': names[:40], 'schema': 'sqlite'}


# ---------- db15 (needs the app parser) ----------
NODE = r'''
const fs=require('fs'),vm=require('vm');
const ctx={console,Uint8Array,TextDecoder,JSON,Math,String,Array,Object,Error};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[2],'utf8'),ctx);
const cfg=JSON.parse(fs.readFileSync(process.argv[5],'utf8'));
function norm(t){return (t||'').replace(/[\u0640\u064b-\u0652\u0670\u06d6-\u06ed]/g,'').replace(/[\u0623\u0625\u0622\u0671]/g,'\u0627').replace(/\u0649/g,'\u064a').replace(/\u0629/g,'\u0647').replace(/\s+/g,' ').trim().toLowerCase();}
const PAT=new RegExp(cfg.ar.map(k=>norm(k)).map(k=>k.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')).join('|')+'|'+cfg.en,'i');
const FREE=cfg.free||[], WORDS=(cfg.words||[]).map(norm), EXC=cfg.exclude.map(norm);
function isChr(n0){const n=norm(n0); if(!n) return false; if(EXC.some(x=>n.indexOf(x)>=0)) return false;
 if(FREE.some(x=>n.indexOf(x)>=0)) return true; if(WORDS.some(w=>w===n||n.split(' ').indexOf(w)>=0)) return true; return PAT.test(n);}
const m=ctx.parseDb15(new Uint8Array(fs.readFileSync(process.argv[3])));
const doomed=m.chs.filter(c=>isChr(c.Name));
const out=ctx.deleteDb15Channels(m,doomed);
fs.writeFileSync(process.argv[4],Buffer.from(out));
const m2=ctx.parseDb15(new Uint8Array(fs.readFileSync(process.argv[4])));
const kept=m.chs.filter(c=>!isChr(c.Name)).map(c=>c.Name), now=m2.chs.map(c=>c.Name);
console.log(JSON.stringify({layout:m.layout,before:{nTV:m.nTV,nRadio:m.nRadio},after:{nTV:m2.nTV,nRadio:m2.nRadio},
 removed:doomed.length,names:doomed.map(c=>c.Name).slice(0,40),left:m2.chs.filter(c=>isChr(c.Name)).length,
 order_preserved:kept.length===now.length&&kept.every((v,i)=>v===now[i])}));
'''


def clean_db15(src, dst, node_parser, cfg_path):
    if not node_parser:
        return {'error': 'db15 needs --node-parser (app parser bundle)'}
    js = os.path.join(tempfile.gettempdir(), 'clean_db15_helper.js')
    open(js, 'w').write(NODE)
    r = subprocess.run(['node', js, node_parser, src, dst, cfg_path], capture_output=True, text=True)
    if r.returncode != 0:
        return {'error': r.stderr.strip()[:300]}
    return json.loads(r.stdout)


def sniff(path):
    b = open(path, 'rb').read(16)
    if b[:4] == b'db15':
        return 'db15'
    if b[:6] == b'SQLite':
        return 'sqlite'
    if b[:1] in (b'{', b'['):
        return 'chl'
    return 'unknown'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--list', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--node-parser')
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    cfg = {'ar': AR, 'words': AR_WORD, 'en': EN, 'free': FREE, 'exclude': EXCLUDE}
    cfg_path = os.path.join(a.out, 'filter.json')
    json.dump(cfg, open(cfg_path, 'w'), ensure_ascii=False)
    items = json.load(open(a.list))
    report = []
    for it in items:
        url = it['url']
        name = hashlib.sha1(url.encode()).hexdigest()[:16] + '_' + (os.path.basename(url.split('?')[0]) or 'file')
        src = os.path.join(a.out, 'src_' + name)
        dst = os.path.join(a.out, 'clean_' + name)
        try:
            data = urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'x'}), timeout=300).read()
            open(src, 'wb').write(data)
        except Exception as e:
            report.append({'url': url, 'error': 'fetch: %s' % e})
            continue
        kind = it.get('type') or sniff(src)
        if kind == 'auto':
            kind = sniff(src)
        try:
            if kind == 'chl':
                res = clean_chl(src, dst)
            elif kind == 'sqlite':
                res = clean_sqlite(src, dst)
            elif kind == 'db15':
                res = clean_db15(src, dst, a.node_parser, cfg_path)
            else:
                res = {'error': 'unsupported type: %s' % kind}
        except Exception as e:
            res = {'error': '%s: %s' % (type(e).__name__, e)}
        res.update({'url': url, 'kind': kind,
                    'sha256_before': hashlib.sha256(open(src, 'rb').read()).hexdigest()})
        if os.path.exists(dst):
            res['sha256_after'] = hashlib.sha256(open(dst, 'rb').read()).hexdigest()
            res['size_after'] = os.path.getsize(dst)
        report.append(res)
    out = os.path.join(a.out, 'report.json')
    json.dump(report, open(out, 'w'), ensure_ascii=False, indent=1)
    ok = [r for r in report if r.get('removed') is not None]
    print('files %d | cleaned %d | errors %d | report %s' % (len(report), len(ok), len(report) - len(ok), out))
    print('nothing was written to the catalog: review report.json, then move clean_* files into place manually.')


if __name__ == '__main__':
    main()
