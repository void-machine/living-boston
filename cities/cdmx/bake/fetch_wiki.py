"""Mexico City version of Long Beach's: English and Spanish Wikipedia.
Which places here have a Wikipedia article or a picture on Wikimedia Commons, from Wikidata (CC0).
  fetch_wiki.py <G>/records      writes <G>/records/wikidata.json, once; delete it to refresh
Only the list is fetched: each item's name, where it is, its English article's title and its picture's file name. The
article's words and the picture are fetched later, one at a time, when somebody opens a building's card
(server/src/main.ts, /city/wiki/...). The area is asked for in small squares because the query service times out on it whole."""
import json, os, sys, time, requests
from geo import S as SOUTH, W as WEST, N as NORTH, E as EAST

OUT = sys.argv[1]; P = f'{OUT}/wikidata.json'
if os.path.exists(P) and os.path.getsize(P): sys.exit(0)
H = requests.Session(); H.headers['User-Agent'] = 'open-data-client/1.0'
Q = """SELECT ?item ?name ?esname ?loc ?article ?esarticle ?image ?type WHERE {
  SERVICE wikibase:box { ?item wdt:P625 ?loc . bd:serviceParam wikibase:cornerSouthWest "Point(%f %f)"^^geo:wktLiteral . bd:serviceParam wikibase:cornerNorthEast "Point(%f %f)"^^geo:wktLiteral . }
  OPTIONAL { ?item rdfs:label ?name . FILTER(LANG(?name) = "en") } OPTIONAL { ?item wdt:P18 ?image } OPTIONAL { ?item wdt:P31 ?type } OPTIONAL { ?article schema:about ?item ; schema:isPartOf <https://en.wikipedia.org/> }
  OPTIONAL { ?item rdfs:label ?esname . FILTER(LANG(?esname) = "es") } OPTIONAL { ?esarticle schema:about ?item ; schema:isPartOf <https://es.wikipedia.org/> } }"""
items = {}
def square(w, s, e, n, depth=0):
    """One square of the area; a square that is too busy to answer in time is asked for again as four."""
    try:
        r = H.get('https://query.wikidata.org/sparql', params={'query': Q % (w, s, e, n), 'format': 'json'}, timeout=60); ok = r.status_code == 200
    except requests.RequestException: ok = False
    time.sleep(1.5)
    if not ok:
        if depth >= 4: raise SystemExit(f'wikidata: no answer for {w:.4f},{s:.4f} to {e:.4f},{n:.4f}')
        mx, my = (w + e) / 2, (s + n) / 2; time.sleep(5)
        for q in ((w, s, mx, my), (mx, s, e, my), (w, my, mx, n), (mx, my, e, n)): square(*q, depth + 1)
        return
    for b in r.json()['results']['bindings']:
        q = b['item']['value'].rsplit('/', 1)[-1]; lon, lat = (float(v) for v in b['loc']['value'][6:-1].split()); it = items.setdefault(q, {'q': q, 'n': '', 'lat': lat, 'lon': lon})
        if 'name' in b: it['n'] = b['name']['value']
        if 'article' in b: it['a'] = requests.utils.unquote(b['article']['value'].rsplit('/wiki/', 1)[-1]).replace('_', ' ')
        if 'esname' in b and not it['n']: it['n'] = b['esname']['value']
        if 'esarticle' in b and 'es' not in it: it['es'] = requests.utils.unquote(b['esarticle']['value'].rsplit('/wiki/', 1)[-1]).replace('_', ' ')
        if 'image' in b and 'i' not in it: it['i'] = requests.utils.unquote(b['image']['value'].rsplit('/Special:FilePath/', 1)[-1])
        if 'type' in b: it.setdefault('t', set()).add(b['type']['value'].rsplit('/', 1)[-1])
K = 5
for i in range(K):
    for j in range(K):
        square(WEST + (EAST - WEST) * i / K, SOUTH + (NORTH - SOUTH) * j / K, WEST + (EAST - WEST) * (i + 1) / K, SOUTH + (NORTH - SOUTH) * (j + 1) / K)
        print(f'square {i},{j}: {len(items)} so far', flush=True)
# Many things have a place on the map without being a building: a neighbourhood, a street, a battle. A building's card
# should only carry an article about a building, so each item's kinds are checked against "architectural structure".
kinds = sorted({t for v in items.values() for t in v.get('t', ())}); built = set()
for k in range(0, len(kinds), 120):
    q = 'SELECT ?t WHERE { VALUES ?t { %s } ?t wdt:P279* wd:Q811979 }' % ' '.join('wd:' + t for t in kinds[k:k + 120])
    for attempt in range(4):
        try:
            r = H.get('https://query.wikidata.org/sparql', params={'query': q, 'format': 'json'}, timeout=60)
            if r.status_code == 200: break
        except requests.RequestException: pass
        time.sleep(8 * (attempt + 1))
    else: raise SystemExit('wikidata: could not sort the kinds of thing')
    built |= {b['t']['value'].rsplit('/', 1)[-1] for b in r.json()['results']['bindings']}; time.sleep(1.5)
for v in items.values():
    v['b'] = 1 if built & v.pop('t', set()) else 0
    es = v.pop('es', None)
    if es and not v.get('a'): v['a'] = 'es:' + es          # English wins; else Spanish, marked for the server
out = [v for v in items.values() if v.get('a') or v.get('i')]
json.dump(out, open(P, 'w'), separators=(',', ':'), ensure_ascii=False)
print(len(kinds), 'kinds of thing,', len(built), 'of them structures;', sum(v['b'] for v in out), 'kept items are structures')
print(len(items), 'items;', len(out), 'kept:', sum(1 for v in out if v.get('a')), 'with an article,', sum(1 for v in out if v.get('i')), 'with a picture')
