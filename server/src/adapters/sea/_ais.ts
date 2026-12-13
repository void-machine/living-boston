import { createHash, randomBytes } from 'node:crypto';
import { MPS_PER_KNOT, type AdapterContext } from '../../core/adapter.ts';
import type { Entity } from '../../../../shared/model.ts';
import { CITY } from '../../../../shared/city.ts';

/** The water ships are followed on: [south, west, north, east]. A city names it in city.json (the harbor and its approaches); without that, its bounds. */
export const SEA: readonly [number, number, number, number] = CITY.sea ?? [CITY.bounds.south, CITY.bounds.west, CITY.bounds.north, CITY.bounds.east];

export interface Static { name?: string; type?: number; length?: number; beam?: number; dest?: string; call?: string; imo?: number; draught?: number; t?: number }
export interface Fix { mmsi: string; lat: number; lon: number; sog?: number; cog?: number; hdg?: number; nav?: number; t: number }

const NAV: Record<number, string> = {
  0: 'Under way', 1: 'At anchor', 2: 'Not under command', 3: 'Restricted maneuverability', 4: 'Constrained by draft', 5: 'Moored',
  6: 'Aground', 7: 'Fishing', 8: 'Under sail', 11: 'Towing astern', 12: 'Pushing ahead or towing alongside', 14: 'Distress beacon active',
};
const BOXES = /^(MSC|MAERSK|COSCO|EVER |OOCL|CMA CGM|ZIM|ONE |YM |HAPAG|APL |HMM)/;

/** Ship-and-cargo type (ITU-R M.1371) to the renderer's classes. */
export function shipClass(s: Static): { class: string; kindName: string } {
  const t = s.type ?? 0, len = s.length ?? 0, n = s.name ?? '';
  if (t === 30) return { class: 'fishing', kindName: 'Fishing vessel' };
  if (t === 31 || t === 32) return { class: 'tug', kindName: 'Towing vessel' };
  if (t === 33) return { class: 'other', kindName: 'Dredger' };
  if (t === 34) return { class: 'other', kindName: 'Dive vessel' };
  if (t === 35) return { class: 'other', kindName: 'Military vessel' };
  if (t === 36) return { class: 'sailing', kindName: 'Sailing vessel' };
  if (t === 37) return { class: 'pleasure', kindName: 'Pleasure craft' };
  if (t >= 40 && t <= 49) return { class: 'ferry', kindName: 'High-speed craft' };
  if (t === 50) return { class: 'pilot', kindName: 'Pilot boat' };
  if (t === 51) return { class: 'other', kindName: 'Search and rescue vessel' };
  if (t === 52) return { class: 'tug', kindName: 'Tug' };
  if (t === 55) return { class: 'other', kindName: 'Law enforcement vessel' };
  if (t === 58) return { class: 'other', kindName: 'Medical transport' };
  if (t >= 60 && t <= 69) return len >= 150 ? { class: 'cruise', kindName: 'Cruise ship' } : { class: 'passenger', kindName: 'Passenger vessel' };
  if (t >= 70 && t <= 79) return len >= 130 && BOXES.test(n) ? { class: 'container', kindName: 'Container ship' } : { class: 'cargo', kindName: 'Cargo ship' };
  if (t >= 80 && t <= 89) return { class: 'tanker', kindName: 'Tanker' };
  return { class: /^(R\/?V|RV) /.test(n) ? 'research' : 'other', kindName: t >= 90 ? 'Vessel' : 'Vessel (type not reported)' };
}

/** Position + static → entity. Small private boats are shown, but neither named nor numbered. */
/**
 * AIS sizes are what each crew typed into its transponder. The bow and stern distances top out at 511 m and the sides at 63 m,
 * and those ceilings (or nonsense near them) are common on small craft. No ship afloat is longer than about 460 m or wider than
 * about 75 m, so a size past that is dropped and the vessel is drawn at the default size instead.
 */
const sane = (s: Static): Static => { if (!((s.length ?? 0) < 460)) delete s.length; if (!((s.beam ?? 0) < 75)) delete s.beam; return s; };

export class Fleet {
  private salt: string;
  readonly statics: Map<string, Static>;
  private dirty = false; private saved = Date.now();
  constructor(private source: string, private ctx: AdapterContext) {
    this.salt = ctx.cacheGet<string>('salt') ?? randomBytes(12).toString('hex');
    ctx.cacheSet('salt', this.salt);
    this.statics = new Map((ctx.cacheGet<[string, Static][]>('static') ?? []).map(([m, s]) => [m, sane(s)]));
  }
  learn(mmsi: string, s: Static) {
    const old = this.statics.get(mmsi) ?? {}, next: Static = { ...old, t: Date.now() };
    for (const [k, v] of Object.entries(s)) if (v !== undefined && v !== '' && v !== 0) (next as any)[k] = v;
    sane(next);
    this.statics.delete(mmsi); this.statics.set(mmsi, next); this.dirty = true;
    if (this.statics.size > 3000) this.statics.delete(this.statics.keys().next().value!);
  }
  save(force = false) {
    if (!this.dirty || (!force && Date.now() - this.saved < 120e3)) return;
    this.ctx.cacheSet('static', [...this.statics], 30 * 864e5); this.dirty = false; this.saved = Date.now();
  }
  entity(f: Fix): Entity | undefined {
    if (!/^[2-7]\d{8}$/.test(f.mmsi)) return; // ships only: no shore stations, aids, SAR aircraft or beacons
    const [s, w, n, e] = SEA;
    if (!(f.lat >= s && f.lat <= n && f.lon >= w && f.lon <= e)) return;
    const st = this.statics.get(f.mmsi) ?? {}, c = shipClass(st);
    const priv = (c.class === 'pleasure' || c.class === 'sailing' || !st.type) && !((st.length ?? 0) >= 24);
    const still = f.nav === 1 || f.nav === 5 || (f.sog ?? 0) < 0.3, knots = f.sog != null && f.sog < 102 ? f.sog : undefined;
    const hdg = f.hdg != null && f.hdg < 360 ? f.hdg : f.cog != null && f.cog < 360 && (knots ?? 0) > 0.5 ? f.cog : undefined;
    return {
      id: `${this.source}:${createHash('sha1').update(this.salt + f.mmsi).digest('hex').slice(0, 12)}`,
      kind: 'vessel', source: this.source, basis: 'observed', label: priv || !st.name ? c.kindName : nice(st.name),
      lat: f.lat, lon: f.lon, heading: hdg, speed: knots == null ? undefined : knots * MPS_PER_KNOT, t: f.t,
      expires: f.t + (still ? 60 : 12) * 60e3,
      props: {
        class: c.class, type: c.kindName, status: f.nav != null ? NAV[f.nav] : undefined, length: st.length, beam: st.beam,
        ...(priv ? {} : { mmsi: f.mmsi, imo: st.imo, call: st.call, dest: st.dest ? nice(st.dest) : undefined, draft: st.draught }),
      },
    };
  }
}
/** AIS text is upper case, @-padded and free-form. */
export const clean = (s: unknown) => String(s ?? '').replace(/@+.*$/, '').replace(/[^\x20-\x7e]/g, '').replace(/\s+/g, ' ').trim() || undefined;
const nice = (s: string) => s.toLowerCase().replace(/(^|[\s.(/>-])([a-z])/g, (_, a, b) => a + b.toUpperCase()).replace(/\b(Msc|Cma|Cgm|Usns|Uscgc|Rv|Ii|Iii|Iv|Us)\b/g, (x) => x.toUpperCase());

/** Boats a transit feed already draws (ferries that report their own position, route and destination), by name.
 *  An AIS feed skips them, so a ferry is one boat on the water and not two. */
export const transitBoats = new Map<string, number>();
export const boatKey = (s: unknown) => String(s ?? '').toLowerCase().replace(/[^a-z0-9]/g, '');
export const isTransitBoat = (name: unknown, now = Date.now()) => { const k = boatKey(name), t = k ? transitBoats.get(k) : undefined; return t != null && now - t < 15 * 60e3; };

/** Which vessels each feed saw last, so two feeds never draw the same ship twice. */
export const seen = new Map<string, { source: string; t: number }>();
export function claim(mmsi: string, source: string, t: number): boolean {
  const o = seen.get(mmsi);
  if (o && o.source !== source && t < o.t + 180e3) return false;
  seen.set(mmsi, { source, t });
  if (seen.size > 5000) seen.delete(seen.keys().next().value!);
  return true;
}
