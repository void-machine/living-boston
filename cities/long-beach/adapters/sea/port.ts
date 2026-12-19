import { localDate, localTime, defineAdapter } from '../../../../server/src/core/adapter.ts';
import type { Entity } from '../../../../shared/model.ts';

/** IMF PortWatch: satellite-AIS port calls per day for the Los Angeles-Long Beach port complex (one port in PortWatch). Published weekly, about a week behind. */
const PW = 'https://services9.arcgis.com/weJ1QsnbMYJlCHdG/arcgis/rest/services/Daily_Ports_Data/FeatureServer/0/query?f=json&where=';
const portwatch = defineAdapter({
  id: 'portwatch-long-beach',
  intervalMs: 3600e3, // data changes weekly; the query is slow and fails now and then, so retry hourly but fetch at most twice a day
  async poll(ctx) {
    const kept = ctx.cacheGet<Entity[]>('port-v2'); if (kept) return ctx.setEntities(kept);
    const from = localDate(Date.now() - 45 * 864e5); // the layer rejects ORDER BY, so sort here
    const d = await ctx.json(`${PW}portid%3D%27port664%27+AND+date%3E%3D%27${from}%27&outFields=date,portcalls,portcalls_container,portcalls_tanker,portcalls_dry_bulk,portcalls_general_cargo,portcalls_roro`, { timeoutMs: 70e3 });
    const rows = (d.features ?? []).map((f: any) => f.attributes).sort((a: any, b: any) => a.date.localeCompare(b.date)).slice(-7);
    const last = rows.at(-1); if (!last) throw new Error('PortWatch: ' + (d.error?.message ?? 'no rows'));
    const t = localTime(last.date + ' 12:00')!; if (Date.now() - t > 40 * 864e5) throw new Error('PortWatch tail is stale: ' + last.date);
    const sum = (k: string) => rows.reduce((a: number, r: any) => a + (r[k] ?? 0), 0);
    const list: Entity[] = [{
      id: 'portwatch-long-beach:port664', kind: 'gauge', source: 'portwatch-long-beach', basis: 'historical', label: 'Port of Los Angeles-Long Beach', lat: 33.7465, lon: -118.2245, t,
      props: {
        status: `${sum('portcalls')} cargo ship calls in the week to ${last.date}`, url: 'https://portwatch.imf.org/',
        readings: [['Container ships', 'portcalls_container'], ['Tankers', 'portcalls_tanker'], ['Vehicle carriers', 'portcalls_roro'], ['Bulk carriers', 'portcalls_dry_bulk'], ['General cargo', 'portcalls_general_cargo']].map(([name, k]) => ({ name, value: sum(k), unit: 'calls/week' })),
      },
    }];
    ctx.setEntities(list); ctx.cacheSet('port-v2', list, 12 * 3600e3);
  },
});

export default portwatch;
