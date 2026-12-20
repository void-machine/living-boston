import { defineAdapter, ts } from '../../../../server/src/core/adapter.ts';
import { inBounds, type Entity } from '../../../../shared/model.ts';

/** EcoBici docks (GBFS, published on EcoBici's own "Datos Abiertos" page). The feed regenerates every ~10 s. */
const BASE = 'https://gbfs.mex.lyftbikes.com/gbfs/es';
type Info = [id: string, name: string, lat: number, lon: number, capacity: number];
let info: Info[] | undefined, infoAt = 0;

export default defineAdapter({
  id: 'ecobici',
  intervalMs: 60e3,
  async poll(ctx) {
    if (!info || Date.now() - infoAt > 6 * 3600e3) {
      const d = await ctx.json<any>(`${BASE}/station_information.json`);
      info = d.data.stations.map((s: any): Info => [s.station_id, s.name, s.lat, s.lon, s.capacity]); infoAt = Date.now();
    }
    const s = await ctx.json<any>(`${BASE}/station_status.json`), by = new Map<string, any>(s.data.stations.map((x: any) => [x.station_id, x])), feed = ts(s.last_updated)!;
    const out: Entity[] = [];
    for (const [id, name, lat, lon, capacity] of info!) {
      const x = by.get(id); if (!x || !x.is_installed || !lat || !inBounds(lat, lon)) continue;
      const ebikes = x.num_ebikes_available ?? 0, t = x.last_reported > 1e9 ? ts(x.last_reported)! : feed, out0 = !x.is_renting && !x.is_returning;
      out.push({
        id: 'ecobici:' + id, kind: 'bikeshare', source: 'ecobici', label: name, lat, lon, t, basis: 'observed', expires: Date.now() + 15 * 60e3,
        props: { bikes: x.num_bikes_available, ebikes, docks: x.num_docks_available, capacity, status: out0 ? 'Out of service' : !x.is_renting ? 'Returns only' : !x.is_returning ? 'Rentals only' : undefined, url: 'https://ecobici.cdmx.gob.mx/' },
      });
    }
    if (!out.length) throw new Error('no EcoBici stations in feed');
    ctx.setEntities(out);
  },
});
