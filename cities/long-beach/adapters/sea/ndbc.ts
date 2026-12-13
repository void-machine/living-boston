import { defineAdapter } from '../../../../server/src/core/adapter.ts';
import type { Entity } from '../../../../shared/model.ts';
import { readings } from '../../../../server/src/adapters/env/_readings.ts';

const r = (v: number, n = 2) => Math.round(v * 10 ** n) / 10 ** n;
/** The map and its approaches: San Pedro Bay out to the Scripps buoys off the breakwater. */
const SEA_BOX = { south: 33.5, north: 33.95, west: -118.45, east: -117.95 };
/** Scripps CDIP 215, inside the Long Beach breakwater: waves, swell period and direction, water temperature. */
const MAIN = '46256';
const mm = (v: string | undefined) => (v === undefined || v === 'MM' ? undefined : +v);

const ndbc = defineAdapter({
  id: 'ndbc',
  intervalMs: 10 * 60e3,
  async poll(ctx) {
    const parse = (txt: string) => { const L = txt.split('\n'), h = L[0].replace('#', '').trim().split(/\s+/); return L.slice(2).filter(Boolean).map((l) => Object.fromEntries(l.trim().split(/\s+/).map((v, i) => [h[i], v]))); };
    const when = (o: any) => Date.UTC(+(o.YY ?? o.YYYY), +o.MM - 1, +o.DD, +o.hh, +o.mm);
    const [main, all] = await Promise.allSettled([ctx.text(`https://www.ndbc.noaa.gov/data/realtime2/${MAIN}.txt`), ctx.text('https://www.ndbc.noaa.gov/data/latest_obs/latest_obs.txt')]);
    if (main.status === 'rejected' && all.status === 'rejected') throw main.reason;
    if (main.status === 'fulfilled') {
      const rows = parse(main.value).slice(0, 18).filter((o: any) => Date.now() - when(o) < 3 * 3600e3), first = (k: string) => { for (const o of rows) { const v = mm((o as any)[k]); if (v !== undefined) return v; } return undefined; };
      const vis = first('VIS');
      if (rows.length) ctx.env('sea', JSON.parse(JSON.stringify({ waveM: first('WVHT'), periodS: first('DPD'), dirDeg: first('MWD'), waterTempC: first('WTMP'), windMps: first('WSPD'), windDir: first('WDIR'), visibilityM: vis === undefined ? undefined : r(vis * 1852, 0), gustMps: first('GST'), airTempC: first('ATMP'), pressureHpa: first('PRES'), station: 'NDBC 46256, Long Beach Channel (Scripps CDIP 215)' })), when(rows[0]));
    }
    if (all.status !== 'fulfilled') return;
    let names = ctx.cacheGet<Record<string, string>>('names');
    if (!names) {
      names = {};
      const x = await ctx.text('https://www.ndbc.noaa.gov/activestations.xml');
      for (const m of x.matchAll(/<station id="(\w+)"[^>]*?name="([^"]*)"/g)) names[m[1].toUpperCase()] = m[2].replace(/&amp;/g, '&').replace(/&apos;|&#39;/g, '’');
      ctx.cacheSet('names', names, 7 * 864e5);
    }
    const out: Entity[] = [];
    for (const o of parse(all.value) as any[]) {
      const lat = +o.LAT, lon = +o.LON, t = when(o);
      if (lat < SEA_BOX.south || lat > SEA_BOX.north || lon < SEA_BOX.west || lon > SEA_BOX.east || Date.now() - t > 4 * 3600e3) continue;
      const rd = readings([['Waves', mm(o.WVHT), 'm'], ['Wave period', mm(o.DPD), 's'], ['Wave direction', mm(o.MWD), '°'], ['Wind', mm(o.WSPD), 'm/s'], ['Gust', mm(o.GST), 'm/s'], ['Wind from', mm(o.WDIR), '°'], ['Air', mm(o.ATMP), '°C'], ['Water', mm(o.WTMP), '°C'], ['Pressure', mm(o.PRES), 'hPa']]);
      if (!rd.length) continue;
      out.push({ id: 'ndbc:' + o.STN, kind: 'buoy', source: 'ndbc', basis: 'observed', label: (names![o.STN.toUpperCase()] ?? 'NDBC ' + o.STN).replace(/^\d{7} - /, '').replace(/\b([A-Z]{3,})\b/g, (w: string) => (/^(NOS|NDBC)$/.test(w) ? w : w[0] + w.slice(1).toLowerCase())), lat, lon, t, props: { readings: rd, status: 'Station ' + o.STN, url: `https://www.ndbc.noaa.gov/station_page.php?station=${o.STN}` } });
    }
    ctx.setEntities(out);
  },
});

export default ndbc;
