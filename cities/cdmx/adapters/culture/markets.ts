import { readFileSync } from 'node:fs';
import { defineAdapter } from '../../../../server/src/core/adapter.ts';
import type { CityEvent } from '../../../../shared/model.ts';

/** Mexico City's markets, from OpenStreetMap (ODbL, © OpenStreetMap contributors), extracted by cities/cdmx/bake/markets.py
 *  into cities/cdmx/adapters/culture/markets.json. The map already shows every market as a place; a market known to open on certain days
 *  (opening_hours, or a weekday in its name, as tianguis often have) is also today's event on those days.
 *  OSM maps only a small share of the city's 1,000+ tianguis; the official list (datos.cdmx.gob.mx) would add the rest. */
type Market = { n: string; lat: number; lon: number; k: 'tianguis' | 'mercado' | 'market'; d?: number[]; h?: string };
const MARKETS: Market[] = JSON.parse(readFileSync(new URL('./markets.json', import.meta.url), 'utf8'));
const DAYS_ES = ['lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado', 'domingo'];
const CREDIT = '© OpenStreetMap contributors (ODbL)';

/** Today in Mexico City (no daylight saving since 2022): weekday 0 = Monday, and when today ends. */
function today(now: number) {
  const local = new Date(now - 6 * 36e5), wd = (local.getUTCDay() + 6) % 7;
  const end = Date.UTC(local.getUTCFullYear(), local.getUTCMonth(), local.getUTCDate() + 1) + 6 * 36e5;
  return { wd, end, start: end - 864e5 };
}

export default defineAdapter({
  id: 'markets',
  intervalMs: 30 * 60e3,
  async poll(ctx) {
    const now = Date.now(), { wd, start, end } = today(now);
    // every market is already a baked place ("Marketplace" in search), so only today's markets are added, as events
    const ev: CityEvent[] = MARKETS.flatMap((m, i) => (m.d?.includes(wd) && m.d.length < 7 ? [{
      id: `markets:${i}:${start}`, kind: 'market' as const, source: 'markets', title: `${m.n} is on today`,
      detail: `${m.k === 'tianguis' ? 'Tianguis (street market)' : 'Market'} open on ${m.d.map((d) => DAYS_ES[d]).join(', ')}${m.h ? ` (${m.h})` : ''}. From OpenStreetMap; check locally.`,
      lat: m.lat, lon: m.lon, place: m.n, t: start, start, end, severity: 0 as const, basis: 'scheduled' as const, expires: end, props: { credit: CREDIT },
    }] : []));
    ctx.setEntities([]); // clears market pins an earlier version added
    ctx.setEvents(ev);
  },
});
