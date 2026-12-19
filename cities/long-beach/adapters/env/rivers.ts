import { defineAdapter, ts, FT } from '../../../../server/src/core/adapter.ts';
import { inBounds, type CityEvent, type Entity } from '../../../../shared/model.ts';
import { readings } from '../../../../server/src/adapters/env/_readings.ts';

/** Rivers and channels under the map: NOAA's National Water Prediction Service gauges (the Los Angeles River, Compton Creek and
 * others, most run by LA County Public Works) with their flood categories. From Boston's nwps feed, which also draws them here. */
const r = (v: number, n = 2) => Math.round(v * 10 ** n) / 10 ** n;
const FLOOD: Record<string, 1 | 2 | 3> = { action: 1, minor: 2, moderate: 3, major: 3 };
const nwps = defineAdapter({
  id: 'nwps',
  intervalMs: 20 * 60e3,
  async poll(ctx) {
    const d = await ctx.json('https://api.water.noaa.gov/nwps/v1/gauges?bbox.xmin=-118.36&bbox.ymin=33.63&bbox.xmax=-118.03&bbox.ymax=33.91&srid=EPSG_4326', { timeoutMs: 40000 });
    const gauges: object[] = [], ev: CityEvent[] = []; let newest = 0;
    for (const g of d.gauges ?? []) {
      const o = g.status?.observed, f = g.status?.forecast, t = ts(o?.validTime); if (!o || !t || o.primary === -999 || Date.now() - t > 6 * 3600e3) continue;
      const u = o.primaryUnit === 'ft', m = (x: number) => (u ? x * FT : x), fc = f && f.primary !== -999 && ts(f.validTime)! > Date.now() ? f : null;
      const name = g.name.replace(/ \(IN MLLW\)/, '');
      gauges.push({ id: g.lid, name, lat: g.latitude, lon: g.longitude, stageM: r(m(o.primary)), category: String(o.floodCategory).replace(/_/g, ' '), forecastPeakM: fc ? r(m(fc.primary)) : undefined, t }); newest = Math.max(newest, t);
      const sev = FLOOD[o.floodCategory], fsev = fc ? FLOOD[fc.floodCategory] : undefined;
      if (sev || fsev) ev.push({
        id: 'nwps:flood-' + g.lid, kind: 'flood', source: 'nwps', title: `${name}: ${sev ? `at ${o.floodCategory} stage` : `forecast to reach ${fc.floodCategory} stage`}`, lat: g.latitude, lon: g.longitude, t,
        start: sev ? t : ts(fc.validTime), severity: (sev ?? fsev)!, basis: sev ? 'observed' : 'estimated', url: `https://water.noaa.gov/gauges/${g.lid}`, props: { stage: o.primary + ' ' + o.primaryUnit },
      });
    }
    if (!gauges.length) throw new Error('no current NWPS gauges');
    // Long Beach has no live USGS gauges, so this adapter draws the gauges too
    ctx.env('rivers', JSON.parse(JSON.stringify({ gauges })), newest); ctx.setEvents(ev);
    ctx.setEntities((gauges as { id: string; name: string; lat: number; lon: number; stageM: number; category: string; forecastPeakM?: number; t: number }[])
      .filter((g) => inBounds(g.lat, g.lon))
      .map((g): Entity => ({ id: 'nwps:' + g.id, kind: 'gauge', source: 'nwps', basis: 'observed', label: g.name.replace(/\b([A-Z])([A-Z]+)\b/g, (_, a: string, b: string) => a + b.toLowerCase()), lat: g.lat, lon: g.lon, t: g.t,
        props: { readings: readings([['Water level', g.stageM, 'm above gauge datum'], ...(g.forecastPeakM != null ? [['Forecast peak', g.forecastPeakM, 'm'] as [string, number, string]] : [])]), status: g.category === 'not defined' ? 'No flood stages set' : g.category, url: `https://water.noaa.gov/gauges/${g.id}` } })));
  },
});


export default [nwps];
