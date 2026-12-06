/**
 * Time zones. The device's IANA zone comes from Intl; the list of zones comes from
 * Intl.supportedValuesOf('timeZone') when the JS engine provides it (the system tz
 * database). Older engines get a list of zone NAMES only (no offsets are stored here);
 * every offset shown is computed by Intl for the current moment, so DST is always right.
 * The server validates every zone again with its own tz database.
 */

const ZONE_NAME = /^[A-Za-z][A-Za-z0-9_+\-]*(\/[A-Za-z0-9_+\-]+){0,2}$/;

/** Used only when the engine cannot list zones. Names, not offsets. */
const COMMON_ZONES = [
  'America/New_York', 'America/Chicago', 'America/Denver', 'America/Phoenix', 'America/Los_Angeles',
  'America/Anchorage', 'Pacific/Honolulu', 'America/Toronto', 'America/Vancouver', 'America/Halifax',
  'America/St_Johns', 'America/Mexico_City', 'America/Bogota', 'America/Lima', 'America/Santiago',
  'America/Sao_Paulo', 'America/Argentina/Buenos_Aires', 'Atlantic/Reykjavik', 'Europe/London', 'Europe/Dublin',
  'Europe/Lisbon', 'Europe/Madrid', 'Europe/Paris', 'Europe/Brussels', 'Europe/Amsterdam', 'Europe/Berlin',
  'Europe/Zurich', 'Europe/Vienna', 'Europe/Rome', 'Europe/Stockholm', 'Europe/Oslo', 'Europe/Copenhagen',
  'Europe/Helsinki', 'Europe/Warsaw', 'Europe/Prague', 'Europe/Budapest', 'Europe/Athens', 'Europe/Bucharest',
  'Europe/Istanbul', 'Europe/Kyiv', 'Europe/Moscow', 'Africa/Casablanca', 'Africa/Lagos', 'Africa/Cairo',
  'Africa/Johannesburg', 'Africa/Nairobi', 'Asia/Jerusalem', 'Asia/Riyadh', 'Asia/Dubai', 'Asia/Tehran',
  'Asia/Karachi', 'Asia/Kolkata', 'Asia/Kathmandu', 'Asia/Dhaka', 'Asia/Bangkok', 'Asia/Jakarta',
  'Asia/Singapore', 'Asia/Kuala_Lumpur', 'Asia/Manila', 'Asia/Hong_Kong', 'Asia/Shanghai', 'Asia/Taipei',
  'Asia/Seoul', 'Asia/Tokyo', 'Australia/Perth', 'Australia/Adelaide', 'Australia/Brisbane', 'Australia/Sydney',
  'Australia/Melbourne', 'Pacific/Auckland', 'Pacific/Fiji', 'UTC',
];

export function isZoneName(z: unknown): z is string {
  return typeof z === 'string' && z.length <= 64 && ZONE_NAME.test(z);
}

/** True if this engine can format dates in the zone (i.e. knows it). */
export function engineKnowsZone(zone: string): boolean {
  if (!isZoneName(zone)) return false;
  try {
    new Intl.DateTimeFormat('en-US', { timeZone: zone }).format(0);
    return true;
  } catch {
    return false;
  }
}

export function deviceTimeZone(): string | null {
  try {
    const z = Intl.DateTimeFormat().resolvedOptions().timeZone;
    return isZoneName(z) ? z : null;
  } catch {
    return null;
  }
}

export function allTimeZones(): string[] {
  try {
    const f = (Intl as unknown as { supportedValuesOf?: (k: string) => string[] }).supportedValuesOf;
    const list = f ? f('timeZone') : null;
    if (list && list.length > 50) return [...list];
  } catch {
    /* fall back */
  }
  return [...COMMON_ZONES];
}

/** "GMT+1", "GMT-4", "GMT+5:30" for `zone` at `at` (from Intl; '' if unavailable). */
export function offsetLabel(zone: string, at: Date = new Date()): string {
  for (const style of ['shortOffset', 'short'] as const) {
    try {
      const parts = new Intl.DateTimeFormat('en-US', { timeZone: zone, timeZoneName: style }).formatToParts(at);
      const name = parts.find((p) => p.type === 'timeZoneName')?.value;
      if (name && /^(GMT|UTC)/.test(name)) return name.replace(/^UTC/, 'GMT').replace(/^GMT[+-]0$/, 'GMT');
      if (name && style === 'short') return name;
    } catch {
      /* try the next style */
    }
  }
  return '';
}

/** "Europe/Amsterdam" -> "Amsterdam"; "America/Argentina/Buenos_Aires" -> "Buenos Aires". */
export function zoneCity(zone: string): string {
  const last = zone.split('/').pop() ?? zone;
  return last.replace(/_/g, ' ');
}

export function zoneLabel(zone: string, at: Date = new Date()): string {
  const off = offsetLabel(zone, at);
  return off ? `${zoneCity(zone)} (${off})` : zoneCity(zone);
}

export function searchTimeZones(query: string, zones: string[] = allTimeZones()): string[] {
  const q = query.trim().toLowerCase().replace(/\s+/g, '_');
  if (!q) return zones;
  const starts = zones.filter((z) => zoneCity(z).toLowerCase().replace(/\s+/g, '_').startsWith(q));
  const contains = zones.filter((z) => !starts.includes(z) && z.toLowerCase().includes(q));
  return [...starts, ...contains];
}
