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

# ---- join and write
for d in ('r', 'rv'):
    os.makedirs(f'{OUT}/{d}', exist_ok=True)
    for f in glob.glob(f'{OUT}/{d}/*'): os.remove(f)
tot = got = withy = 0; H = hashlib.sha256()
for (tx, ty), c in sorted(TILES.items()):
    pts = shapely.points(c); b = np.full(len(c), -1, 'i4'); pi, gi = TREE.query(pts, predicate='within'); b[pi] = gi
    miss = np.flatnonzero(b < 0)
    if len(miss):                                                        # an L-shaped building's middle can fall just outside its lot
        near = TREE.query_nearest(pts[miss], max_distance=6, all_matches=False); b[miss[near[0]]] = near[1]
    recs, vals, idx, out = [], [], {}, []
    for g in b:
        r = REC[g] if g >= 0 else None
        if not r: out.append(-1); continue
        if g not in idx: idx[g] = len(recs); recs.append(r); vals.append(VAL[g])
        out.append(idx[g]); got += 1; withy += 'y' in r
    tot += len(c)
    if recs:
        body = gzip.compress(json.dumps({'p': recs, 'b': out}, separators=(',', ':'), ensure_ascii=False).encode(), 9, mtime=0); H.update(body)
        open(f'{OUT}/r/{tx}_{ty}.json.gz', 'wb').write(body)
        open(f'{OUT}/rv/{tx}_{ty}.json.gz', 'wb').write(gzip.compress(json.dumps({'v': vals}, separators=(',', ':')).encode(), 9, mtime=0))
SRCNAME = 'Los Angeles County Assessor, via County of Los Angeles Enterprise GIS (LA County Parcels), 2026 roll'
meta = {'v': H.hexdigest()[:10], 'built': time.strftime('%Y-%m-%d'), 'by': 'parcel', 'year': 2026,
        'sources': {k: SRCNAME for k in ('a', 'u', 'y', 'n', 's')}}
json.dump(meta, open(f'{OUT}/r/meta.json', 'w'), separators=(',', ':'))
json.dump({'v': meta['v'], 'note': 'Assessed values by the same index as r/: [total, land, building, roll year]. Not shown on cards.', 'source': SRCNAME}, open(f'{OUT}/rv/meta.json', 'w'), separators=(',', ':'))
log('records for', got, 'of', tot, 'buildings;', withy, 'with a year built;', len(glob.glob(f'{OUT}/r/*.json.gz')), 'tiles; version', meta['v'])
