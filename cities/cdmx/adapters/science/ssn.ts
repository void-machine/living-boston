import { defineAdapter, distM, localTime } from '../../../../server/src/core/adapter.ts';
import { CENTER, type CityEvent } from '../../../../shared/model.ts';
import { CITY } from '../../../../shared/city.ts';

/** Mexico's Servicio Sismológico Nacional (UNAM): its RSS of the latest quakes, which catches small Mexican ones USGS misses.
 *  Only http works (https is refused). Terms: non-profit use, citing the full source. Never imitate the SASMEX alert siren. */
const RSS = 'http://www.ssn.unam.mx/rss/ultimos-sismos.xml';
const CREDIT = 'SSN: Universidad Nacional Autónoma de México, Instituto de Geofísica, Servicio Sismológico Nacional, México. http://www.ssn.unam.mx';

export function parseSsn(xml: string): { mag: number; place: string; lat: number; lon: number; depthKm?: number; t: number; url?: string }[] {
  const out = [];
  for (const it of xml.split('<item>').slice(1)) {
    const title = /<title>([\s\S]*?)<\/title>/.exec(it)?.[1]?.trim() ?? '';
    const m = /^([\d.]+),\s*(.*)$/.exec(title); if (!m) continue;
    const ll = /Lat\/Lon:\s*(-?[\d.]+)\s*\/\s*(-?[\d.]+)/.exec(it), date = /Fecha:\s*(\d{4}-\d{2}-\d{2} \d{2}:\d{2})/.exec(it), dep = /Profundidad:\s*([\d.]+)\s*km/.exec(it);
    const t = date ? localTime(date[1]) : undefined; // SSN gives Mexico City time
    if (!ll || !t) continue;
    const url = /<link>\s*(?:<!\[CDATA\[)?\s*(\S+?)\s*(?:\]\]>)?\s*<\/link>/.exec(it)?.[1];
    out.push({ mag: +m[1], place: m[2].replace(/\s+/g, ' '), lat: +ll[1], lon: +ll[2], depthKm: dep ? +dep[1] : undefined, t, url });
  }
  return out;
}

export default defineAdapter({
  id: 'ssn-earthquakes',
  intervalMs: 5 * 60e3,
  async poll(ctx) {
    const xml = await ctx.text(RSS);
    if (!/<rss/.test(xml)) throw new Error('unexpected SSN response');
    const now = Date.now(), ev: CityEvent[] = [];
    for (const q of parseSsn(xml)) {
      const km = Math.round(distM(q.lat, q.lon, CENTER.lat, CENTER.lon) / 1000), local = km <= 400;
      ev.push({
        id: `ssn-earthquakes:${q.t}:${q.lat}:${q.lon}`, kind: 'earthquake', source: 'ssn-earthquakes', title: `Magnitude ${q.mag.toFixed(1)} earthquake, ${q.place}`,
        detail: `${km} km from ${CITY.name}${q.depthKm !== undefined ? `, ${Math.round(q.depthKm)} km deep` : ''}. Source: Servicio Sismológico Nacional (UNAM).`,
        lat: q.lat, lon: q.lon, place: q.place, t: q.t, start: q.t, severity: local ? (q.mag >= 5 ? 3 : q.mag >= 4 ? 2 : 1) : 0,
        basis: now - q.t < 2 * 864e5 ? 'observed' : 'historical', url: 'http://www.ssn.unam.mx/sismicidad/ultimos/', expires: q.t + 3 * 864e5,
        props: { mag: q.mag, depthKm: q.depthKm, km, local, credit: CREDIT },
      });
    }
    if (!ev.length) throw new Error('no quakes parsed from SSN feed');
    ctx.setEvents(ev);
  },
});
