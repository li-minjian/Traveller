import type { AgentPrice } from '../../api/client';

/**
 * Day and time of an ISO 8601 moment as it is at that place: "17.12. 07:05".
 * Read from the text, not through Date, which would turn it into the
 * browser's time zone.
 */
export function placeTime(iso: string | undefined): { day: string; time: string } | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(iso ?? '');
  if (!match) return null;
  const [, , month, day, hour, minute] = match;
  return { day: `${day}.${month}.`, time: `${hour}:${minute}` };
}

export function timeRange(departure?: string, arrival?: string): string | null {
  const start = placeTime(departure);
  const end = placeTime(arrival);
  if (!start || !end) return null;
  return start.day === end.day
    ? `${start.day} ${start.time}–${end.time}`
    : `${start.day} ${start.time} – ${end.day} ${end.time}`;
}

export function money(amount: number, currency = 'EUR'): string {
  return new Intl.NumberFormat('de-DE', { style: 'currency', currency }).format(amount);
}

export function price(value: AgentPrice | null | undefined): string {
  return value ? money(value.amount, value.currency) : 'Preis unbekannt';
}

export function seconds(ms: number): string {
  return `${new Intl.NumberFormat('de-DE', { maximumFractionDigits: 1 }).format(ms / 1000)} s`;
}
