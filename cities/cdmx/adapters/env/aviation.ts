import { defineAdapter, distM } from '../../../../server/src/core/adapter.ts';
import { CENTER, type CityEvent } from '../../../../shared/model.ts';
import { CITY } from '../../../../shared/city.ts';

/** Aviation weather for Mexico City from the US National Weather Service's Aviation Weather Center (aviationweather.gov,
 *  public domain): volcanic ash SIGMETs near the city (Popocatépetl is 70 km away) and the airport forecast (TAF) when it
 *  calls for something worth knowing (storms, hail, fog, ash, low visibility). No key. */
const SIG = 'https://aviationweather.gov/api/data/isigmet?format=json&hazard=va';
const TAF = 'https://aviationweather.gov/api/data/taf?ids=MMMX&format=json';
const NEAR_KM = 300;
const WX: [RegExp, string, number][] = [
  [/\bVA\b/, 'volcanic ash', 3], [/GR\b/, 'hail', 2], [/TS/, 'thunderstorms', 2], [/\bFG\b/, 'fog', 1], [/\+RA|\+SHRA/, 'heavy rain', 1],
];

export default defineAdapter({
  id: 'aviation-weather',
  intervalMs: 15 * 60e3,
  async poll(ctx) {
    const now = Date.now(), ev: CityEvent[] = [];
    const sig = (await ctx.json(SIG)) as any[];
    if (!Array.isArray(sig)) throw new Error('unexpected SIGMET response');
    for (const s of sig) {
      const pts: { lat: number; lon: number }[] = Array.isArray(s.coords) ? s.coords : [];
      if (!pts.length) continue;
      const lat = pts.reduce((a, p) => a + p.lat, 0) / pts.length, lon = pts.reduce((a, p) => a + p.lon, 0) / pts.length;
      const km = Math.round(Math.min(...pts.map((p) => distM(p.lat, p.lon, CENTER.lat, CENTER.lon))) / 1000);
      if (km > NEAR_KM) continue;
      const until = (s.validTimeTo ?? 0) * 1000, volcano = String(s.qualifier ?? '').replace(/\b\w+/g, (w: string) => w[0] + w.slice(1).toLowerCase());
      ev.push({
        id: `aviation-weather:va:${s.icaoId}:${s.seriesId}:${s.validTimeFrom}`, kind: 'weather-alert', source: 'aviation-weather',
        title: `Volcanic ash${volcano ? ` from ${volcano}` : ''}`,
        detail: `Aviation warning (SIGMET): ash cloud ${km <= 5 ? 'over' : `${km} km from`} ${CITY.name}, surface to ${s.top ? `${Math.round(s.top / 100) * 100} ft` : 'unknown height'}${s.dir ? `, moving ${s.dir}` : ''}. Flights may be affected; ashfall is possible downwind.`,
        lat, lon, t: now, start: (s.validTimeFrom ?? 0) * 1000, severity: km <= 100 ? 3 : 2, basis: 'observed', url: 'https://aviationweather.gov/gfa/#sigmet', expires: until || now + 6 * 36e5,
        props: { km, raw: s.rawSigmet, credit: 'NOAA Aviation Weather Center' },
      });
    }
    const taf = ((await ctx.json(TAF)) as any[])?.[0];
    if (taf?.rawTAF) {
      const hits = WX.filter(([re]) => re.test(taf.rawTAF));
      if (hits.length) {
        const top = hits[0];
        ev.push({
          id: `aviation-weather:taf:${taf.issueTime}`, kind: 'weather-alert', source: 'aviation-weather',
          title: `Airport forecast: ${hits.map((h) => h[1]).join(', ')}`,
          detail: `The Mexico City airport (MMMX) forecast for the next ${Math.round(((taf.validTimeTo - taf.validTimeFrom) || 86400) / 3600)} hours mentions ${hits.map((h) => h[1]).join(' and ')}. Raw TAF: ${taf.rawTAF}`,
          lat: taf.lat ?? 19.436, lon: taf.lon ?? -99.072, t: Date.parse(taf.issueTime) || now, start: taf.validTimeFrom * 1000, severity: (top[2] >= 2 ? 2 : 1) as 1 | 2,
          basis: "scheduled", url: 'https://aviationweather.gov/data/taf/?ids=MMMX', expires: taf.validTimeTo * 1000,
          props: { raw: taf.rawTAF, credit: 'NOAA Aviation Weather Center' },
        });
      }
    }
    ctx.setEvents(ev);
  },
});
