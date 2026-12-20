import { defineAdapter, ts, localDate, MPS_PER_KNOT } from '../../../../server/src/core/adapter.ts';
import { CENTER } from '../../../../shared/model.ts';
import { CITY } from '../../../../shared/city.ts';

/** Mexico City weather: the airport's METAR (AICM, MMMX) for what is happening now, Open-Meteo for the rest. */
const OM = `https://api.open-meteo.com/v1/forecast?latitude=${CENTER.lat}&longitude=${CENTER.lon}&wind_speed_unit=ms&timeformat=unixtime&timezone=${encodeURIComponent(CITY.tz)}`;
const AWC = 'https://aviationweather.gov/api/data/metar?ids=MMMX&format=json&hours=2';
type Wx = 'clear' | 'cloudy' | 'fog' | 'rain' | 'snow' | 'sleet' | 'thunder';

/** WMO weather code (Open-Meteo) → our condition. */
function wmo(code: number, cloud: number): Wx {
  if (code >= 95) return 'thunder';
  if ([56, 57, 66, 67].includes(code)) return 'sleet';
  if ((code >= 71 && code <= 77) || code === 85 || code === 86) return 'snow';
  if ((code >= 51 && code <= 65) || (code >= 80 && code <= 82)) return 'rain';
  if (code === 45 || code === 48) return 'fog';
  return cloud >= 0.5 ? 'cloudy' : 'clear';
}

const OKTA: Record<string, number> = { CLR: 0, SKC: 0, NSC: 0, CAVOK: 0, FEW: 0.19, SCT: 0.44, BKN: 0.75, OVC: 1, VV: 1 };
const num = (v: unknown): number | undefined => (typeof v === 'number' && Number.isFinite(v) ? v : undefined);
const r = (v: number | undefined, n = 1) => (v === undefined ? undefined : Math.round(v * 10 ** n) / 10 ** n);
const clean = <T extends object>(o: T): T => Object.fromEntries(Object.entries(o).filter(([, v]) => v !== undefined && v !== null)) as T;
/** Magnus formula. */
const rh = (t?: number, d?: number) => (t === undefined || d === undefined ? undefined
  : Math.min(100, 100 * Math.exp((17.625 * d) / (243.04 + d) - (17.625 * t) / (243.04 + t))));

interface Obs { t: number; tempC?: number; dewC?: number; windMps?: number; windDir?: number; gustMps?: number; pressureHpa?: number; visibilityM?: number; wx?: Wx; haze: boolean; layers: { amount: number; baseM?: number }[] }
function fromMetar(m: any): Obs | undefined {
  const t = ts(m?.obsTime); if (!t) return undefined;
  const raw = String(m.rawOb ?? ''), w = String(m.wxString ?? '').split(/\s+/).filter((x) => x && !x.startsWith('VC')), has = (re: RegExp) => w.some((x) => re.test(x));
  const wx: Wx | undefined = has(/TS/) ? 'thunder' : has(/PL|FZRA|FZDZ|GS|GR/) || (has(/RA/) && has(/SN/)) ? 'sleet' : has(/SN|SG/) ? 'snow' : has(/RA|DZ|UP/) ? 'rain' : has(/FG/) ? 'fog' : undefined;
  const vis = /^([\d.]+)/.exec(String(m.visib ?? ''));
  return {
    t, tempC: num(m.temp), dewC: num(m.dewp), windMps: num(m.wspd) !== undefined ? m.wspd * MPS_PER_KNOT : undefined, windDir: num(m.wdir),
    gustMps: num(m.wgst) !== undefined ? m.wgst * MPS_PER_KNOT : undefined, pressureHpa: num(m.slp) ?? num(m.altim),
    visibilityM: vis ? Math.round(+vis[1] * 1609.344) : undefined, wx, haze: /\b(HZ|FU)\b|HZY/.test(raw),
    layers: (m.clouds ?? []).map((l: any) => ({ amount: OKTA[l.cover] ?? 0, baseM: num(l.base) !== undefined ? l.base * 0.3048 : undefined })),
  };
}

const weather = defineAdapter({
  id: 'weather-now',
  intervalMs: 5 * 60e3,
  staleAfterMs: 40 * 60e3,
  async poll(ctx) {
    const [a, c] = await Promise.allSettled([
      ctx.json(AWC),
      ctx.json(OM + '&current=temperature_2m,apparent_temperature,dew_point_2m,relative_humidity_2m,wind_speed_10m,wind_direction_10m,wind_gusts_10m,pressure_msl,visibility,cloud_cover,cloud_cover_low,cloud_cover_mid,cloud_cover_high,precipitation,rain,weather_code,is_day'),
    ]);
    const m = a.status === 'fulfilled' && Array.isArray(a.value) ? fromMetar(a.value[0]) : undefined;
    const o = m && Date.now() - m.t < 100 * 60e3 ? m : undefined, om = c.status === 'fulfilled' ? c.value?.current : undefined;
    if (!o && !om) throw (c as PromiseRejectedResult).reason ?? new Error('no current weather from any source');
    const per = om ? 3600 / (om.interval || 900) : 0, pct = (v: any) => (num(v) !== undefined ? v / 100 : undefined);
    // The airport's ceilometer sees only the lowest few km: above that, trust the model.
    const band = (lo: number, hi: number) => { const l = o?.layers.filter((x) => x.baseM !== undefined && x.baseM >= lo && x.baseM < hi); return l?.length ? Math.max(...l.map((x) => x.amount)) : undefined; };
    const sky = !!o?.layers.length, low = band(0, 2000) ?? (sky ? 0 : pct(om?.cloud_cover_low)), mid = band(2000, 6000) ?? pct(om?.cloud_cover_mid), high = band(6000, 2e4) ?? pct(om?.cloud_cover_high);
    const cloud = sky ? Math.max(...o!.layers.map((l) => l.amount), mid ?? 0, high ?? 0) : pct(om?.cloud_cover);
    ctx.env('weather', clean({
      tempC: r(o?.tempC ?? om?.temperature_2m), feelsC: r(om?.apparent_temperature ?? o?.tempC), dewC: r(o?.dewC ?? om?.dew_point_2m),
      humidity: r(rh(o?.tempC, o?.dewC) ?? om?.relative_humidity_2m, 0),
      windMps: r(o?.windMps ?? om?.wind_speed_10m), windDir: r(o?.windDir ?? om?.wind_direction_10m, 0),
      gustMps: r(o ? o.gustMps : om?.wind_gusts_10m), pressureHpa: r(o?.pressureHpa ?? om?.pressure_msl), visibilityM: r(o?.visibilityM ?? om?.visibility, 0),
      cloud: r(cloud, 2), cloudLow: r(low, 2), cloudMid: r(mid, 2), cloudHigh: r(high, 2),
      precipMmH: r(num(om?.precipitation) !== undefined ? om.precipitation * per : undefined, 2),
      rainMmH: r(num(om?.rain) !== undefined ? om.rain * per : undefined, 2),
      text: o?.haze ? 'Haze' : undefined, isDay: om ? om.is_day === 1 : undefined,
      wx: o?.wx ?? (om ? wmo(om.weather_code, cloud ?? 0) : cloud !== undefined && cloud >= 0.5 ? 'cloudy' : 'clear'),
      sources: [o ? 'AICM (MMMX) METAR via aviationweather.gov' : undefined, om ? 'Open-Meteo current' + (o ? ' (upper cloud, precipitation, gaps)' : '') : undefined].filter(Boolean),
    }), o?.t ?? ts(om.time)!, o ? 'observed' : 'estimated');
  },
});

const forecast = defineAdapter({
  id: 'weather-forecast',
  intervalMs: 30 * 60e3,
  async poll(ctx) {
    const d = await ctx.json(OM + '&forecast_days=4&past_days=10&hourly=temperature_2m,cloud_cover,precipitation,wind_speed_10m,wind_direction_10m,weather_code,precipitation_probability&daily=temperature_2m_max,temperature_2m_min,precipitation_sum');
    const h = d.hourly, now = Date.now(), hourly: any[] = [];
    for (let i = 0; i < h.time.length && hourly.length < 48; i++) {
      const t = h.time[i] * 1000; if (t < now - 3600e3) continue;
      const c = (h.cloud_cover[i] ?? 0) / 100;
      hourly.push(clean({ t, tempC: h.temperature_2m[i], cloud: c, precipMmH: h.precipitation[i], windMps: h.wind_speed_10m[i], windDir: h.wind_direction_10m[i], wx: wmo(h.weather_code[i] ?? 0, c), pop: h.precipitation_probability[i] == null ? undefined : h.precipitation_probability[i] / 100 }));
    }
    if (!hourly.length) throw new Error('forecast has no future hours');
    const days: any[] = [];
    for (let i = 0; i < d.daily.time.length; i++) {
      const date = localDate(d.daily.time[i] * 1000 + 6 * 3600e3); if (date >= localDate(now)) continue;
      days.push({ date, minC: d.daily.temperature_2m_min[i], maxC: d.daily.temperature_2m_max[i], precipMm: d.daily.precipitation_sum[i], source: 'Open-Meteo' });
    }
    ctx.env('forecast', { hourly, historyDays: days.slice(-10), sources: ['Open-Meteo'] }, now, 'estimated');
  },
});

/** Air quality from the CAMS model (Open-Meteo): a model, not measurements, until official station data can be used. */
const air = defineAdapter({
  id: 'air-quality',
  intervalMs: 20 * 60e3,
  async poll(ctx) {
    const d = await ctx.json(`https://air-quality-api.open-meteo.com/v1/air-quality?latitude=${CENTER.lat}&longitude=${CENTER.lon}&timeformat=unixtime&current=us_aqi,pm2_5,pm10,ozone,nitrogen_dioxide,carbon_monoxide,aerosol_optical_depth,dust,uv_index,uv_index_clear_sky&hourly=uv_index&forecast_days=1&timezone=${encodeURIComponent(CITY.tz)}`);
    const c = d.current; if (!c || num(c.us_aqi) === undefined) throw new Error('no current air quality in response');
    const aqi = c.us_aqi, category = ['Good', 'Moderate', 'Unhealthy for sensitive groups', 'Unhealthy', 'Very unhealthy', 'Hazardous'][aqi <= 50 ? 0 : aqi <= 100 ? 1 : aqi <= 150 ? 2 : aqi <= 200 ? 3 : aqi <= 300 ? 4 : 5];
    ctx.env('air', clean({ aqi, category, pm25: c.pm2_5, pm10: c.pm10, ozone: c.ozone, no2: c.nitrogen_dioxide, dust: c.dust, aod: c.aerosol_optical_depth, unit: 'µg/m³', stations: [], sources: ['CAMS model via Open-Meteo (estimate, not station measurements)'] }), c.time * 1000, 'estimated');
    const max = Math.max(...(d.hourly?.uv_index ?? []).filter((v: any) => v != null));
    ctx.env('uv', clean({ uv: c.uv_index, clearSky: c.uv_index_clear_sky, maxToday: Number.isFinite(max) ? max : undefined, source: 'CAMS model via Open-Meteo' }), c.time * 1000, 'estimated');
  },
});

export default [weather, forecast, air];
