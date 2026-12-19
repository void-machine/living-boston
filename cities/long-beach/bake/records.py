"""Give each baked building a record from the Los Angeles County Assessor's parcels.
  records.py <G>/records <OUT>     reads <OUT>/b/*.bin.gz, writes <OUT>/r/<tx>_<ty>.json.gz, <OUT>/r/meta.json,
                                   and <OUT>/rv/<tx>_<ty>.json.gz (assessed values, kept apart: the card does not show them)
The tiles themselves are not changed. A building is matched by the middle of its box falling inside a parcel.

Source: LA County Parcels on the County's Enterprise GIS (public.gis.lacounty.gov), which carries the Assessor's roll
without owner names. Licence: LA County Enterprise GIS terms of use (copy, publish, adapt; cite the County; no
suggestion of endorsement). The parcels are downloaded once into <G>/records/parcels.jsonl; delete it to fetch again.

A record (short keys, all optional), shared by every building on the parcel:
  a address · u use · y year built · n homes (units) · s floor area, sq ft
Kept apart for a later values view, by the same index:  v [assessed value, land, building] in dollars, year
"""
import gzip, glob, hashlib, json, os, re, struct, sys, time, urllib.parse, urllib.request
import numpy as np, shapely
from shapely import STRtree
from geo import fwd, inv, TILE

SRC, OUT = sys.argv[1], sys.argv[2]
log = lambda *a: print(time.strftime('%H:%M:%S'), *a, flush=True)
LAYER = 'https://public.gis.lacounty.gov/public/rest/services/LACounty_Cache/LACounty_Parcel/MapServer/0/query'
FIELDS = ['AIN', 'SitusFullAddress', 'SitusHouseNo', 'SitusStreet', 'SitusCity', 'UseType', 'UseDescription', 'Roll_Year', 'Roll_LandValue', 'Roll_ImpValue'] + \
         [f'{k}{i}' for i in range(1, 6) for k in ('YearBuilt', 'Units', 'SQFTmain')]

def post(params, tries=4):
    data = urllib.parse.urlencode({**params, 'f': 'json'}).encode()
    for k in range(tries):
        try:
            req = urllib.request.Request(LAYER, data=data, headers={'User-Agent': 'living-city-map (open-data client)'})
            d = json.loads(urllib.request.urlopen(req, timeout=120).read())
            if 'error' in d: raise RuntimeError(d['error'])
            return d
        except Exception as e:
            if k == tries - 1: raise
            log('retry', k + 1, e); time.sleep(5 * (k + 1))

# ---- buildings, from the tiles as baked (same reading as Boston's records.py)
def info(path):
    b = gzip.open(path).read(); assert b[:4] == b'LBT2', path
    n = struct.unpack_from('<I', b, 4)[0]; o, c, t, w = json.loads(b[8:8 + n])['s']['info']; rows = c // w; raw = np.frombuffer(b, 'u1', rows * w * 2, 8 + n + o).reshape(w, 2, rows)
    z = raw[:, 0].astype('i4') | (raw[:, 1].astype('i4') << 8); d = (z >> 1) ^ -(z & 1)
    return np.cumsum(d, axis=1).astype('i2').T
TILES = {}
for f in sorted(glob.glob(f'{OUT}/b/*.bin.gz')):
    tx, ty = map(int, os.path.basename(f)[:-7].split('_')); I = info(f)
    if len(I): TILES[tx, ty] = np.column_stack([tx * TILE + 500 + (I[:, 0].astype('f8') + I[:, 2]) / 8, ty * TILE + 500 + (I[:, 1].astype('f8') + I[:, 3]) / 8])
log('buildings', sum(len(v) for v in TILES.values()), 'in', len(TILES), 'tiles')

# ---- parcels: every parcel under the map, fetched once
os.makedirs(SRC, exist_ok=True); CACHE = f'{SRC}/parcels.jsonl'
if not os.path.exists(CACHE):
    allx = np.concatenate([c[:, 0] for c in TILES.values()]); alln = np.concatenate([c[:, 1] for c in TILES.values()])
    (w, s), (e, n) = inv(allx.min(), alln.min()), inv(allx.max(), alln.max())
    env = json.dumps({'xmin': float(min(w, e)), 'ymin': float(min(s, n)), 'xmax': float(max(w, e)), 'ymax': float(max(s, n)), 'spatialReference': {'wkid': 4326}})
    ids = post({'where': '1=1', 'geometry': env, 'geometryType': 'esriGeometryEnvelope', 'inSR': 4326, 'spatialRel': 'esriSpatialRelIntersects', 'returnIdsOnly': 'true'})['objectIds'] or []
    ids.sort(); log('parcels to fetch', len(ids))
    with open(CACHE + '.part', 'w') as out:
        for k in range(0, len(ids), 500):
            d = post({'objectIds': ','.join(map(str, ids[k:k + 500])), 'outFields': ','.join(FIELDS), 'returnGeometry': 'true', 'outSR': 4326, 'geometryPrecision': 6})
            for ft in d.get('features', []):
                out.write(json.dumps({'a': ft['attributes'], 'g': (ft.get('geometry') or {}).get('rings')}) + '\n')
            if k % 20000 == 0: log('fetched', k + len(d.get('features', [])))
    os.replace(CACHE + '.part', CACHE)

def title(s):
    s = re.sub(r'\s+', ' ', str(s or '')).strip()
    if not s: return ''
    s = re.sub(r'\b(CA|California)\s+\d{5}(-\d{4})?$', '', s).strip()          # the state and ZIP add nothing on a Long Beach map
    s = re.sub(r'\s+LONG BEACH$', '', s, flags=re.I)                           # the map's own city goes without saying; others stay
    t = ' '.join(w if re.fullmatch(r'\d+\w*|[NSEW]|[NSEW]{2}', w) else w.capitalize() for w in s.split(' '))
    return re.sub(r'\b(\d+)(St|Nd|Rd|Th)\b', lambda m: m.group(1) + m.group(2).lower(), t)
# The Assessor's use labels, made readable; anything not listed is kept as written
USE = {'Single': 'Single-family home', 'Two Units': 'Duplex', 'Three Units (Any Combination)': 'Triplex', 'Four Units (Any Combination)': 'Fourplex',
       'Five or more apartments': 'Apartment building', 'Lgt Manf.Sm. EQPT. Manuf Sm.Shps Instr.Manuf. Prnt Plnts': 'Light manufacturing',
       'Government Parcel': 'Government', 'Warehousing, Distribution, Storage': 'Warehouse and distribution', 'Store Combination': 'Shops with offices or homes',
       'Parking Lots (Commercial Use Properties)': 'Parking', 'Parking Lots (Industrial Use Properties)': 'Parking',
       'Utility Commercial & Mutual: Pumping Plants State Assessed Pr': 'Utility', 'Auto, Recreation EQPT, Construction EQPT, Sales & Service': 'Vehicle sales and service',
       'Restaurants, Cocktail Lounges': 'Restaurant or bar', 'Professional Buildings': 'Professional offices', 'Shopping Centers (Neighborhood, community)': 'Shopping center',
       'Shopping Centers (Regional)': 'Regional shopping center', 'Hotel & Motels': 'Hotel or motel', 'Schools (Private)': 'Private school',
       'Srvc Shps:Radio, TV, Refrig, Pnt Shp': 'Repair shop', 'Clubs., Lodge Halls, Fraternal Organizations': 'Club or lodge hall', 'Homes For Aged & Others': 'Care home',
       'Banks Savings & Loan': 'Bank', 'Petroleum & Gas': 'Oil and gas', 'Office Buildings': 'Office building', 'Stores': 'Shop', 'Churches': 'Church',
       'Hospitals': 'Hospital', 'Golf Courses': 'Golf course', 'Supermarkets': 'Supermarket', 'Department Stores': 'Department store', 'Service Stations': 'Gas station',
       'Mobile Home Parks': 'Mobile home park', 'Mobile Homes': 'Mobile home', 'Food Processing Plants': 'Food processing', 'Athletic & Amusement Facilities': 'Sports and amusement'}
def num(v):
    try: v = float(v)
    except (TypeError, ValueError): return None
    return v if v > 0 else None

geoms, REC, VAL = [], [], []
for line in open(CACHE):
    r = json.loads(line); a, rings = r['a'], r['g']
    if not rings: continue
    try:
        pr = [np.column_stack(fwd(*np.array(ring).T)) for ring in rings if len(ring) >= 4]
        g = shapely.make_valid(shapely.polygons(pr[0], holes=pr[1:] or None)) if pr else None
    except Exception: g = None
    if g is None or g.is_empty: continue
    rec = {}
    addr = title(a.get('SitusFullAddress'))
    if addr: rec['a'] = addr
    use = (a.get('UseDescription') or '').strip()
    if use: rec['u'] = USE.get(use, use)
    years = [int(y) for y in (num(a.get(f'YearBuilt{i}')) for i in range(1, 6)) if y and 1800 <= y <= 2027]
    if years: rec['y'] = min(years)
    units = sum(int(u) for u in (num(a.get(f'Units{i}')) for i in range(1, 6)) if u)
    # the roll counts units of any kind: they are homes only on residential land, and "1 home" says nothing new for a house
    if units and (a.get('UseType') or '').strip() == 'Residential' and not (units == 1 and rec.get('u') in ('Single-family home', 'Mobile home')): rec['n'] = units
    sq = sum(int(x) for x in (num(a.get(f'SQFTmain{i}')) for i in range(1, 6)) if x)
    if sq: rec['s'] = sq
    land, imp = num(a.get('Roll_LandValue')), num(a.get('Roll_ImpValue'))
    val = [int((land or 0) + (imp or 0)), int(land or 0), int(imp or 0), a.get('Roll_Year')] if (land or imp) else None
    geoms.append(g); REC.append(rec); VAL.append(val)
TREE = STRtree(geoms); log('parcels', len(geoms))

# ---- City of Long Beach historic landmarks (MapsLB Historical_Landmarks: name, address, year built, other name), each
# given to the parcel its point falls in. A landmark's researched year beats the Assessor's.
SMALL = {'and', 'of', 'the', 'at', 'on', 'in', 'for', 'de', 'del'}
def name_case(s):
    w = re.sub(r'\s+', ' ', str(s or '')).strip().split(' ')
    return ' '.join(x if re.fullmatch(r"[#\d].*|[IVX]+|[A-Z]\.[A-Z]\.?", x) else (x.lower() if i and x.lower() in SMALL else x[:1].upper() + x[1:].lower()) for i, x in enumerate(w) if x)
nl = 0
try: LMK = json.load(open(f'{SRC}/landmarks.json')).get('features', [])
except OSError: LMK = []; log('no landmarks.json')
for f in LMK:
    a, g = f.get('attributes', {}), f.get('geometry') or {}
    pts = g.get('points') or ([[g['x'], g['y']]] if 'x' in g else [])
    if not pts or not a.get('NAME'): continue
    hit = TREE.query(shapely.points(*fwd(pts[0][0], pts[0][1])), predicate='within')
    if not len(hit): continue
    rec = REC[int(hit[0])]; nm = name_case(a['NAME']); aka = name_case(a.get('AKA')) if a.get('AKA') else ''
    rec['l'] = [nm + (f' ({aka})' if aka and aka.lower() != nm.lower() else ''), 'Long Beach historic landmark', None, 'https://www.longbeach.gov/lbds/planning/preservation/']
    y = re.fullmatch(r'\s*(\d{4})\s*', str(a.get('YEAR_BUILT') or ''))
    if y and 1800 <= int(y.group(1)) <= 2027: rec['y'] = int(y.group(1))
    nl += 1
log('landmarks', len(LMK), 'placed', nl)

# ---- Wikipedia: structures with an article or a picture (fetch_wiki.py, from Wikidata, CC0), each given to the parcel it
# stands on. The record keeps only which item it is; the article's words and the picture are fetched when a card opens.
WIKI = {}
try: WK = [w for w in json.load(open(f'{SRC}/wikidata.json')) if w.get('b')]
except OSError: WK = []; log('no wikidata.json: run fetch_wiki.py for Wikipedia links')
if WK:
    xy = np.column_stack(fwd(np.array([w['lon'] for w in WK]), np.array([w['lat'] for w in WK]))); best = {}
    for pi, gi in zip(*TREE.query(shapely.points(xy), predicate='within')):
        w = WK[pi]; score = (2 if w.get('a') else 0) + (1 if w.get('i') else 0)
        if score > best.get(int(gi), (0,))[0]: best[int(gi)] = (score, w)       # an article beats a picture alone
    for gi, (_, w) in best.items(): REC[gi]['wk'] = [w['q'], w.get('n') or w.get('a') or '', 1 if w.get('a') else 0, 1 if w.get('i') else 0]; WIKI[w['q']] = [w.get('a'), w.get('i')]
    log('wikipedia', len(WK), 'structures,', len(WIKI), 'placed on a parcel')

# ---- join and write
for d in ('r', 'rv'):
    os.makedirs(f'{OUT}/{d}', exist_ok=True)
    for f in glob.glob(f'{OUT}/{d}/*'): os.remove(f)
UNIT = re.compile(r'\s+(Unit|Apt|Ste|Spc|#)\s*\S+$', re.I)
MERGED = {}
def merged(gs):
    """Condominiums: the Assessor maps every unit as its own parcel, stacked on the same lot. One building, one record:
    the address without the unit, the number of units, their floor area and value added up, and any landmark or article."""
    if gs in MERGED: return MERGED[gs]
    rs = [REC[g] for g in gs]; m = {}
    a = next((UNIT.sub('', r['a']) for r in rs if r.get('a')), None)
    if a: m['a'] = a
    m['u'] = 'Condominiums'; m['n'] = len(gs)
    ys = [r['y'] for r in rs if r.get('y')]; sq = sum(r.get('s', 0) for r in rs)
    if ys: m['y'] = min(ys)
    if sq: m['s'] = sq
    for k in ('l', 'wk'):
        hit = next((r[k] for r in rs if r.get(k)), None)
        if hit: m[k] = hit
    vs = [VAL[g] for g in gs if VAL[g]]
    v = [sum(x[0] for x in vs), sum(x[1] for x in vs), sum(x[2] for x in vs), vs[0][3]] if vs else None
    MERGED[gs] = (m, v); return m, v
tot = got = withy = 0; H = hashlib.sha256()
for (tx, ty), c in sorted(TILES.items()):
    pts = shapely.points(c); hits = [[] for _ in range(len(c))]
    pi, gi = TREE.query(pts, predicate='within')
    for p_, g_ in zip(pi, gi): hits[p_].append(int(g_))
    miss = [k for k, h_ in enumerate(hits) if not h_]
    if miss:                                                             # an L-shaped building's middle can fall just outside its lot
        near = TREE.query_nearest(pts[miss], max_distance=6, all_matches=False)
        for p_, g_ in zip(*near): hits[miss[p_]].append(int(g_))
    recs, vals, idx, out = [], [], {}, []
    for h_ in hits:
        key = tuple(sorted(h_))
        if not key: out.append(-1); continue
        r, v = merged(key) if len(key) > 1 else (REC[key[0]], VAL[key[0]])
        if not r: out.append(-1); continue
        if key not in idx: idx[key] = len(recs); recs.append(r); vals.append(v)
        out.append(idx[key]); got += 1; withy += 'y' in r
    tot += len(c)
    if recs:
        body = gzip.compress(json.dumps({'p': recs, 'b': out}, separators=(',', ':'), ensure_ascii=False).encode(), 9, mtime=0); H.update(body)
        open(f'{OUT}/r/{tx}_{ty}.json.gz', 'wb').write(body)
        open(f'{OUT}/rv/{tx}_{ty}.json.gz', 'wb').write(gzip.compress(json.dumps({'v': vals}, separators=(',', ':')).encode(), 9, mtime=0))
SRCNAME = 'Los Angeles County Assessor, via County of Los Angeles Enterprise GIS (LA County Parcels), 2026 roll'
meta = {'v': H.hexdigest()[:10], 'built': time.strftime('%Y-%m-%d'), 'by': 'parcel', 'year': 2026,
        'sources': {**{k: SRCNAME for k in ('a', 'u', 'y', 'n', 's')}, 'l': 'City of Long Beach historic landmarks (MapsLB)'}}
json.dump(meta, open(f'{OUT}/r/meta.json', 'w'), separators=(',', ':'))
json.dump(WIKI, open(f'{OUT}/r/wiki.json', 'w'), separators=(',', ':'), ensure_ascii=False)  # the server fetches articles for these and no others
json.dump({'v': meta['v'], 'note': 'Assessed values by the same index as r/: [total, land, building, roll year]. Not shown on cards.', 'source': SRCNAME}, open(f'{OUT}/rv/meta.json', 'w'), separators=(',', ':'))
log('records for', got, 'of', tot, 'buildings;', withy, 'with a year built;', len(glob.glob(f'{OUT}/r/*.json.gz')), 'tiles; version', meta['v'])
