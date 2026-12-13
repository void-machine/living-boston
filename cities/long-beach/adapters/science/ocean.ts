import { defineAdapter, ts, csv } from '../../../../server/src/core/adapter.ts';

/** Sea surface temperature over San Pedro Bay from the daily JPL MUR satellite analysis (1 km grid, land cells dropped). */
const rows = (t: string) => csv(t).slice(1); // ERDDAP puts units in the second line
const sst = defineAdapter({
  id: 'mur-sst',
  intervalMs: 6 * 3600e3,
  async poll(ctx) {
    const q = 'analysed_sst[(last)][(33.55):10:(33.75)][(-118.3):10:(-118.0)]'.replace(/\[/g, '%5B').replace(/\]/g, '%5D');
    const r = rows(await ctx.text('https://coastwatch.pfeg.noaa.gov/erddap/griddap/jplMURSST41.csv?' + q, { timeoutMs: 60000 })).filter((x) => x.analysed_sst && x.analysed_sst !== 'NaN'), v = r.map((x) => +x.analysed_sst);
    if (!v.length) throw new Error('no SST values');
    ctx.env('sst', { meanC: Math.round((v.reduce((a, b) => a + b, 0) / v.length) * 100) / 100, minC: Math.min(...v), maxC: Math.max(...v), grid: r.map((x) => [+x.latitude, +x.longitude, Math.round(+x.analysed_sst * 100) / 100]), source: 'JPL MUR v4.1 via NOAA CoastWatch', area: 'San Pedro Bay' }, ts(r[0].time));
  },
});

export default sst;
