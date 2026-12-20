"""Mexico City's markets from OpenStreetMap (ODbL): amenity=marketplace inside the city bounds.
  markets.py <region.osm.pbf> <out.json>
Writes [{n name, lat, lon, k 'tianguis'|'mercado'|'market', d [weekdays 0=Mon..6=Sun] or absent, h opening_hours}].
Two passes (the market ways' nodes, then their places) so it needs little memory."""
import json, re, sys, osmium
S, W, N, E = 19.05, -99.37, 19.6, -98.94
src, out = sys.argv[1], sys.argv[2]
ways, pts, need = [], [], set()
for o in osmium.FileProcessor(src, osmium.osm.NODE | osmium.osm.WAY).with_filter(osmium.filter.TagFilter(('amenity', 'marketplace'))):
    t = dict(o.tags)
    if o.is_node():
        if S <= o.location.lat <= N and W <= o.location.lon <= E: pts.append((t, o.location.lat, o.location.lon))
    else:
        refs = [n.ref for n in o.nodes][:12]; ways.append((t, refs)); need.update(refs)
loc = {}
for o in osmium.FileProcessor(src, osmium.osm.NODE).with_filter(osmium.filter.IdFilter(need)):
    loc[o.id] = (o.location.lat, o.location.lon)
for t, refs in ways:
    ll = [loc[r] for r in refs if r in loc]
    if not ll: continue
    lat, lon = sum(a for a, _ in ll) / len(ll), sum(b for _, b in ll) / len(ll)
    if S <= lat <= N and W <= lon <= E: pts.append((t, lat, lon))
DAY = {'mo': 0, 'tu': 1, 'we': 2, 'th': 3, 'fr': 4, 'sa': 5, 'su': 6}
ES = [('lunes', 0), ('martes', 1), ('mi[eé]rcoles', 2), ('jueves', 3), ('viernes', 4), ('s[aá]bado', 5), ('domingo', 6)]
def days(name, oh):
    d = set()
    for m in re.finditer(r'\b(Mo|Tu|We|Th|Fr|Sa|Su)\b(?:\s*-\s*\b(Mo|Tu|We|Th|Fr|Sa|Su)\b)?', oh or ''):
        a = DAY[m.group(1).lower()]; b = DAY[m.group(2).lower()] if m.group(2) else a
        d.update(range(a, b + 1) if a <= b else list(range(a, 7)) + list(range(0, b + 1)))
    if not d:
        for pat, k in ES:
            if re.search(pat, name or '', re.I): d.add(k)
    return sorted(d)
res, seen = [], set()
for t, lat, lon in pts:
    n = (t.get('name') or '').strip()
    if not n: continue
    key = (n.lower(), round(lat, 3), round(lon, 3))
    if key in seen: continue
    seen.add(key)
    k = 'tianguis' if re.search(r'tianguis', n, re.I) else 'mercado' if re.search(r'mercado', n, re.I) else 'market'
    r = {'n': n, 'lat': round(lat, 6), 'lon': round(lon, 6), 'k': k}
    dd = days(n, t.get('opening_hours'))
    if dd: r['d'] = dd
    if t.get('opening_hours'): r['h'] = t['opening_hours'][:80]
    res.append(r)
json.dump(res, open(out, 'w'), ensure_ascii=False, separators=(',', ':'))
print(len(res), 'markets:', sum(r['k'] == 'tianguis' for r in res), 'tianguis,', sum(r['k'] == 'mercado' for r in res), 'mercados,', sum('d' in r for r in res), 'with days')
