"""Give each baked Mexico City building its street address and, for landmarks, its Wikipedia item.
  records.py <G>/records <OUT>     reads <OUT>/b/*.bin.gz, writes <OUT>/r/<tx>_<ty>.json.gz, <OUT>/r/meta.json, <OUT>/r/wiki.json
The tiles themselves are not changed.

Addresses: INEGI's national address points (via OpenAddresses mx/countrywide, clipped from Overture Maps' addresses theme
into <G>/records/ov_addr.parquet). Licence: INEGI Términos de Libre Uso de la Información (reuse, including commercial;
credit INEGI). A point goes to the building whose box holds it, else the nearest building within 25 m. A building with
several points keeps the first numbered one.
Wikipedia: fetch_wiki.py (Wikidata, CC0) writes <G>/records/wikidata.json; a structure goes to the building whose box
holds it, else the nearest within 40 m. An article beats a picture alone.

A record (short keys, all optional):  a address · wk [Wikidata id, name, has article, has picture]
"""
import gzip, glob, hashlib, json, os, re, struct, sys, time
import numpy as np, duckdb
from scipy.spatial import cKDTree
from geo import fwd, TILE

SRC, OUT = sys.argv[1], sys.argv[2]
log = lambda *a: print(time.strftime('%H:%M:%S'), *a, flush=True)

# ---- buildings, from the tiles as baked (same reading as Long Beach's records.py): centre and half-size of each box
def info(path):
    b = gzip.open(path).read(); assert b[:4] == b'LBT2', path
    n = struct.unpack_from('<I', b, 4)[0]; o, c, t, w = json.loads(b[8:8 + n])['s']['info']; rows = c // w; raw = np.frombuffer(b, 'u1', rows * w * 2, 8 + n + o).reshape(w, 2, rows)
    z = raw[:, 0].astype('i4') | (raw[:, 1].astype('i4') << 8); d = (z >> 1) ^ -(z & 1)
    return np.cumsum(d, axis=1).astype('i2').T
KEYS, CX, CY, HX, HY, NI, BASE = [], [], [], [], [], [], []
for f in sorted(glob.glob(f'{OUT}/b/*.bin.gz')):
    tx, ty = map(int, os.path.basename(f)[:-7].split('_')); I = info(f)
    if not len(I): continue
    BASE.append(sum(k[2] for k in KEYS)); KEYS.append((tx, ty, len(I))); NI.append(I[:, 6].astype('i4')); I = I.astype('f8')
    CX.append(tx * TILE + 500 + (I[:, 0] + I[:, 2]) / 8); CY.append(ty * TILE + 500 + (I[:, 1] + I[:, 3]) / 8)
    HX.append(np.abs(I[:, 2] - I[:, 0]) / 8); HY.append(np.abs(I[:, 3] - I[:, 1]) / 8)
CX, CY, HX, HY, NI = (np.concatenate(v) for v in (CX, CY, HX, HY, NI))
TILE_OF = np.repeat(np.arange(len(KEYS)), [k[2] for k in KEYS])
NB = len(CX); TREE = cKDTree(np.column_stack([CX, CY])); log('buildings', NB, 'in', len(KEYS), 'tiles')

def owner(x, y, reach, k=8):
    """For each point, the building whose box holds it (the smallest such), else the nearest centre within reach; -1 if none."""
    if len(x) > 200000: return np.concatenate([owner(x[s:s + 200000], y[s:s + 200000], reach, k) for s in range(0, len(x), 200000)])
    d, j = TREE.query(np.column_stack([x, y]), k=k, distance_upper_bound=max(reach, 150))
    out = np.full(len(x), -1, 'i8')
    for i in range(len(x)):
        best, area = -1, 1e18
        for dd, jj in zip(d[i], j[i]):
            if jj >= NB: break
            if abs(x[i] - CX[jj]) <= HX[jj] + 1 and abs(y[i] - CY[jj]) <= HY[jj] + 1 and HX[jj] * HY[jj] < area: best, area = jj, HX[jj] * HY[jj]
        if best < 0 and d[i][0] <= reach: best = j[i][0]
        out[i] = best
    return out

REC = {}
# ---- addresses
SMALL = {'de', 'del', 'la', 'las', 'los', 'el', 'y', 'e', 'en'}
def tcase(s):
    w = re.sub(r'\s+', ' ', s or '').strip().lower().split(' ')
    return ' '.join(x if not x else (x if i and x in SMALL else x[:1].upper() + x[1:]) for i, x in enumerate(w))
P = f'{SRC}/ov_addr.parquet'
A = duckdb.sql(f"SELECT lon, lat, number, street, address_levels[2].value alc FROM '{P}' WHERE street IS NOT NULL AND street NOT ILIKE '%NINGUNO%' ORDER BY (number IS NULL), id").fetchall()
log('address points', len(A))
x, y = fwd(np.array([a[0] for a in A]), np.array([a[1] for a in A]))
own = owner(np.asarray(x), np.asarray(y), 25); placed = 0
for a, b in zip(A, own):
    if b < 0 or b in REC: continue
    num = (a[2] or '').strip(); num = '' if num.upper() in ('', 'S/N', 'SN', '0') else num
    REC[int(b)] = {'a': f"{tcase(a[3])} {num or 's/n'}" + (f", {a[4]}" if a[4] else '')}; placed += 1
log('buildings with an address', placed)

# ---- Wikipedia
WIKI = {}
try: WK = [w for w in json.load(open(f'{SRC}/wikidata.json')) if w.get('b')]
except OSError: WK = []; log('no wikidata.json: run fetch_wiki.py first')
if WK:
    wx, wy = fwd(np.array([w['lon'] for w in WK]), np.array([w['lat'] for w in WK])); best = {}
    for w, b in zip(WK, owner(np.asarray(wx), np.asarray(wy), 40)):
        if b < 0: continue
        score = (2 if w.get('a') else 0) + (1 if w.get('i') else 0)
        if score > best.get(int(b), (0,))[0]: best[int(b)] = (score, w)
    # a landmark drawn as several parts (domes, wings) shares one name: every part with that name nearby gets the link
    for b, (sc, w) in list(best.items()):
        t = TILE_OF[b]; k = NI[b]
        if k <= 0: continue
        lo, n = BASE[t], KEYS[t][2]; js = lo + np.nonzero(NI[lo:lo + n] == k)[0]
        for j in js[np.hypot(CX[js] - CX[b], CY[js] - CY[b]) < 200]:
            if sc > best.get(int(j), (0,))[0]: best[int(j)] = (sc, w)
    for b, (_, w) in best.items():
        REC.setdefault(b, {})['wk'] = [w['q'], w.get('n') or (w.get('a') or '').removeprefix('es:'), 1 if w.get('a') else 0, 1 if w.get('i') else 0]
        WIKI[w['q']] = [w.get('a'), w.get('i')]
    log('wikipedia', len(WK), 'structures,', len(WIKI), 'placed on a building')

# ---- write, tile by tile
os.makedirs(f'{OUT}/r', exist_ok=True)
for f in glob.glob(f'{OUT}/r/*'): os.remove(f)
H = hashlib.sha256(); base = 0; got = 0
for tx, ty, n in KEYS:
    recs, out, idx = [], [], {}
    for k in range(base, base + n):
        r = REC.get(k)
        if not r: out.append(-1); continue
        key = json.dumps(r, sort_keys=True, ensure_ascii=False)
        if key not in idx: idx[key] = len(recs); recs.append(r)
        out.append(idx[key]); got += 1
    base += n
    if recs:
        body = gzip.compress(json.dumps({'p': recs, 'b': out}, separators=(',', ':'), ensure_ascii=False).encode(), 9, mtime=0); H.update(body)
        open(f'{OUT}/r/{tx}_{ty}.json.gz', 'wb').write(body)
SRCNAME = 'Addresses: INEGI (Instituto Nacional de Estadística y Geografía), via OpenAddresses and Overture Maps'
meta = {'v': H.hexdigest()[:10], 'built': time.strftime('%Y-%m-%d'), 'by': 'building', 'sources': {'a': SRCNAME, 'y': SRCNAME}}
json.dump(meta, open(f'{OUT}/r/meta.json', 'w'), separators=(',', ':'))
json.dump(WIKI, open(f'{OUT}/r/wiki.json', 'w'), separators=(',', ':'), ensure_ascii=False)
log('records for', got, 'of', NB, 'buildings;', len(glob.glob(f'{OUT}/r/*.json.gz')), 'tiles; version', meta['v'])
