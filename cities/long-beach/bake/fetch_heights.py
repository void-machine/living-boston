"""Measured building heights from Los Angeles County (Countywide Building Outlines 2020, LARIAC6), for the map's area.
  fetch_heights.py <G>/heights        writes <G>/heights/la_county_2020.jsonl once (delete it to fetch again)
Each line: {"h": height in metres (the outline's HEIGHT is in feet, the highest major feature, no antennas), "g": rings
in lon/lat}. Courtyards and outlines without a height are skipped. Licence: LA County Enterprise GIS terms of use
(https://egis-lacounty.hub.arcgis.com/pages/terms-of-use): copy, publish, adapt; cite the County; no endorsement."""
import json, os, sys, time, urllib.parse, urllib.request
from geo import S as SOUTH, W as WEST, N as NORTH, E as EAST

OUT = sys.argv[1]; P = f'{OUT}/la_county_2020.jsonl'
if os.path.exists(P) and os.path.getsize(P): sys.exit(0)
os.makedirs(OUT, exist_ok=True)
LAYER = 'https://services.arcgis.com/RmCCgQtiZLDCtblq/arcgis/rest/services/Countywide_Building_Outlines_(2020)/FeatureServer/0/query'
def post(params, tries=5):
    data = urllib.parse.urlencode({**params, 'f': 'json'}).encode()
    for k in range(tries):
        try:
            d = json.loads(urllib.request.urlopen(urllib.request.Request(LAYER, data=data, headers={'User-Agent': 'living-city-map (open-data client)'}), timeout=180).read())
            if 'error' in d: raise RuntimeError(d['error'])
            return d
        except Exception as e:
            if k == tries - 1: raise
            print('retry', k + 1, e, flush=True); time.sleep(5 * (k + 1))
env = json.dumps({'xmin': WEST, 'ymin': SOUTH, 'xmax': EAST, 'ymax': NORTH, 'spatialReference': {'wkid': 4326}})
ids = sorted(post({'where': "CODE='Building' AND HEIGHT>0", 'geometry': env, 'geometryType': 'esriGeometryEnvelope', 'inSR': 4326, 'spatialRel': 'esriSpatialRelIntersects', 'returnIdsOnly': 'true'})['objectIds'] or [])
print('outlines to fetch', len(ids), flush=True); n = 0
with open(P + '.part', 'w') as out:
    for k in range(0, len(ids), 1000):
        d = post({'objectIds': ','.join(map(str, ids[k:k + 1000])), 'outFields': 'HEIGHT', 'returnGeometry': 'true', 'outSR': 4326, 'geometryPrecision': 6})
        for f in d.get('features', []):
            h, g = (f.get('attributes') or {}).get('HEIGHT'), (f.get('geometry') or {}).get('rings')
            if h and h > 0 and g: out.write(json.dumps({'h': round(h * 0.3048, 2), 'g': g}) + '\n'); n += 1
        if k % 50000 == 0: print('fetched', k + len(d.get('features', [])), flush=True)
os.replace(P + '.part', P); print('kept', n, flush=True)
