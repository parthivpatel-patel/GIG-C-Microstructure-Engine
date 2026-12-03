/**
 * Human-readable presentation of display coordinates for charts and 3D axes.
 * These helpers only format already-admitted values for the eye; exact integers and
 * source strings remain available in inspection labels and tables.
 */
export type Tick = {at: number; label: string};

/** Classic "nice number" tick generation (1, 2, 2.5, 5 × 10^k). */
export function niceTicks(min: number, max: number, count = 5): number[] {
  if (!Number.isFinite(min) || !Number.isFinite(max)) return [];
  if (max < min) [min, max] = [max, min];
  if (max === min) return [min];
  const span = max - min, raw = span / Math.max(1, count - 1);
  const power = 10 ** Math.floor(Math.log10(raw)), unit = raw / power;
  const step = (unit <= 1 ? 1 : unit <= 2 ? 2 : unit <= 2.5 ? 2.5 : unit <= 5 ? 5 : 10) * power;
  const first = Math.ceil(min / step - 1e-9) * step, out: number[] = [];
  for (let v = first; v <= max + step * 1e-9 && out.length < 24; v += step) out.push(Math.abs(v) < step * 1e-9 ? 0 : v);
  return out;
}

const group = (value: number, digits: number) =>
  value.toLocaleString('en-US', {minimumFractionDigits: digits, maximumFractionDigits: digits});

/** Financial price display with adaptive precision; never scientific notation for normal prices. */
export function formatPrice(value: number, step?: number): string {
  if (!Number.isFinite(value)) return '—';
  const magnitude = Math.abs(value);
  let digits = magnitude >= 1 ? 2 : magnitude >= 0.01 ? 4 : 6;
  if (step !== undefined && step > 0 && Number.isFinite(step)) {
    const needed = Math.min(8, Math.max(0, Math.ceil(-Math.log10(step) - 1e-9)));
    digits = magnitude >= 1 && needed === 0 ? 0 : Math.max(2, needed);
  }
  return group(value, digits);
}

/** Compact size / volume display: 950, 12.4K, 3.2M, 1.1B. */
export function formatQuantity(value: number): string {
  if (!Number.isFinite(value)) return '—';
  const sign = value < 0 ? '−' : '', v = Math.abs(value);
  if (v >= 1e9) return sign + trim(v / 1e9, 2) + 'B';
  if (v >= 1e6) return sign + trim(v / 1e6, 2) + 'M';
  if (v >= 1e4) return sign + trim(v / 1e3, 1) + 'K';
  if (v >= 100) return sign + group(Math.round(v), 0);
  if (v >= 1) return sign + trim(v, 2);
  if (v === 0) return '0';
  return sign + trim(v, 4);
}
function trim(value: number, digits: number) {
  return digits <= 0 ? String(Math.round(value)) : value.toFixed(digits).replace(/\.?0+$/, '');
}

/** Signed percentage / basis points for returns. */
export function formatReturn(value: number): string {
  if (!Number.isFinite(value)) return '—';
  const bps = value * 10000;
  if (Math.abs(bps) < 100) return (bps > 0 ? '+' : bps < 0 ? '−' : '') + trim(Math.abs(bps), 1) + ' bp';
  return (value > 0 ? '+' : value < 0 ? '−' : '') + trim(Math.abs(value * 100), 2) + '%';
}

/** Non-annualized volatility shown as a percentage of price. */
export function formatVolatility(value: number): string {
  if (!Number.isFinite(value)) return '—';
  return trim(value * 100, value * 100 >= 10 ? 1 : 3) + '%';
}

const EPOCH_NS_FLOOR = 100000000000000000n; // 1973-03-03; smaller integers are relative clocks.

/** Milliseconds since epoch for a source time string, or null when it is not wall-clock time. */
export function wallClockMs(time: string | null | undefined): number | null {
  if (!time || time === 'UNAVAILABLE') return null;
  if (/^[0-9]{1,30}$/.test(time)) {
    const ns = BigInt(time);
    return ns >= EPOCH_NS_FLOOR ? Number(ns / 1000000n) : null;
  }
  const parsed = Date.parse(time);
  return Number.isFinite(parsed) ? parsed : null;
}

function pad(n: number, width = 2) { return String(n).padStart(width, '0'); }
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/**
 * Axis label for a source time. `spanMs` selects the granularity: dates for multi-day
 * windows, clock time otherwise. Relative replay clocks render as elapsed offsets.
 */
export function formatTimeLabel(time: string | null | undefined, spanMs = 0, ordinal?: number): string {
  const ms = wallClockMs(time);
  if (ms !== null) {
    const d = new Date(ms);
    if (spanMs >= 3 * 86400000) return `${MONTHS[d.getUTCMonth()]} ${d.getUTCDate()}`;
    if (spanMs >= 86400000) return `${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())} ${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}`;
    if (spanMs >= 120000) return `${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}`;
    return `${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}:${pad(d.getUTCSeconds())}`;
  }
  if (time && /^[0-9]{1,17}$/.test(time)) return '+' + formatDuration(Number(time) / 1e6);
  return ordinal === undefined ? '—' : `#${ordinal}`;
}

/** Full, unambiguous inspection timestamp. */
export function formatTimestamp(time: string | null | undefined): string {
  const ms = wallClockMs(time);
  if (ms !== null) {
    const d = new Date(ms);
    return `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())} ${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}:${pad(d.getUTCSeconds())}.${pad(d.getUTCMilliseconds(), 3)} UTC`;
  }
  if (time && /^[0-9]{1,17}$/.test(time)) return 'replay +' + formatDuration(Number(time) / 1e6);
  return 'time unavailable';
}

/** Elapsed duration from milliseconds: 850 µs, 120 ms, 1.2 s, 3.4 min, 2.1 h. */
export function formatDuration(ms: number): string {
  if (!Number.isFinite(ms) || ms < 0) return '—';
  if (ms < 1) return trim(ms * 1000, 0) + ' µs';
  if (ms < 1000) return trim(ms, ms < 10 ? 1 : 0) + ' ms';
  if (ms < 60000) return trim(ms / 1000, 1) + ' s';
  if (ms < 3600000) return trim(ms / 60000, 1) + ' min';
  return trim(ms / 3600000, 1) + ' h';
}

/** Data age from a nanosecond count supplied by the backend. */
export function formatAgeNs(ns: unknown): string {
  if (typeof ns === 'number' && Number.isFinite(ns) && ns >= 0) return formatDuration(ns / 1e6);
  if (typeof ns === 'string' && /^[0-9]{1,30}$/.test(ns)) return formatDuration(Number(BigInt(ns) / 1000n) / 1000);
  return '—';
}

/** Ticks for a linear world mapping `world = a + b * value`. */
export function linearTicks(min: number, max: number, toWorld: (value: number) => number,
  label: (value: number, step: number) => string, count = 5): Tick[] {
  const values = niceTicks(min, max, count), step = values.length > 1 ? values[1] - values[0] : 0;
  return values.map(value => ({at: toWorld(value), label: label(value, step)}));
}

/** Up to `count` evenly spaced time ticks chosen from actual retained samples. */
export function sampleTimeTicks(samples: {ordinal: number; time: string}[], toWorld: (ordinal: number) => number, count = 5): Tick[] {
  const unique = [...new Map(samples.map(s => [s.ordinal, s])).values()].sort((a, b) => a.ordinal - b.ordinal);
  if (!unique.length) return [];
  const times = unique.map(s => wallClockMs(s.time)).filter((v): v is number => v !== null);
  const span = times.length > 1 ? Math.max(...times) - Math.min(...times) : 0;
  const picks = unique.length <= count ? unique : Array.from({length: count}, (_, i) => unique[Math.round(i * (unique.length - 1) / (count - 1))]);
  return [...new Map(picks.map(s => [s.ordinal, s])).values()].map(s => ({at: toWorld(s.ordinal), label: formatTimeLabel(s.time, span, s.ordinal)}));
}
