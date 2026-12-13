import type { DateWindow, Money, TripState } from '../../api/client';

export function formatMoney(money: Money) {
  let amount: string;
  try {
    amount = new Intl.NumberFormat('de-DE', {
      style: 'currency',
      currency: money.currency,
    }).format(money.amount);
  } catch {
    // Unknown currency code.
    amount = `${money.amount} ${money.currency}`;
  }
  return `${amount} ${money.basis === 'per_person' ? 'per person' : 'total'}`;
}

/** "238,00 €" – the cost panel uses the same formatting as the design. */
export function formatEuro(amount: number): string {
  return new Intl.NumberFormat('de-DE', {
    style: 'currency',
    currency: 'EUR',
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(amount);
}

/** "€1,800" – compact form for the budget preference chip. */
export function formatBudgetChip(amount: number): string {
  return new Intl.NumberFormat('en-GB', {
    style: 'currency',
    currency: 'EUR',
    maximumFractionDigits: 0,
  }).format(amount);
}

/** "900 €" – short budget label used next to "Budget" in the cost panel. */
export function formatEuroWhole(amount: number): string {
  return `${new Intl.NumberFormat('de-DE', {
    maximumFractionDigits: 0,
  }).format(amount)} €`;
}

/** 235 → "3 h 55 min". */
export function formatDuration(minutes: number) {
  return `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

/**
 * Placeholder duration for a stop until the backend supplies one. Kept in
 * minutes so a real `estimatedMinutes` value can replace it without any
 * formatting changes in the list.
 */
export const DEFAULT_STEP_DURATION_MINUTES = 90;

/** 125 → "2h 05m", 90 → "1h 30m", 45 → "45m". */
export function formatDurationShort(minutes: number): string {
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  if (hours === 0) return `${rest}m`;
  if (rest === 0) return `${hours}h`;
  return `${hours}h ${String(rest).padStart(2, '0')}m`;
}

/**
 * "Flight · 2h 05m" or "≈ 1h 30m" – estimated time shown above a stop's
 * reference card. The transport mode is optional until the backend sends one.
 */
export function formatEstimatedTime(
  minutes: number | null,
  transport: string | null = null,
): string {
  const duration = formatDurationShort(
    minutes ?? DEFAULT_STEP_DURATION_MINUTES,
  );
  return transport ? `${transport} · ${duration}` : `≈ ${duration}`;
}

export function formatStops(stops: number) {
  if (stops === 0) return 'Direct';
  return `${stops} ${stops === 1 ? 'stop' : 'stops'}`;
}

/** HH:MM as written in the ISO string, i.e. local time at that place. */
export function localTime(iso: string) {
  return iso.slice(11, 16);
}

/** DD.MM. as written in the ISO string, without time-zone conversion. */
export function localDate(iso: string) {
  return `${iso.slice(8, 10)}.${iso.slice(5, 7)}.`;
}

function parseDay(iso: string): Date {
  return new Date(`${iso}T00:00:00`);
}

/** "12–18 Oct" or "28 Sep – 4 Oct". Null when the window is empty. */
export function formatDateWindow(window: DateWindow | null): string | null {
  if (!window) return null;
  const start = parseDay(window.earliest);
  const end = parseDay(window.latest);
  if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime())) return null;

  const month = (date: Date) =>
    new Intl.DateTimeFormat('en-GB', { month: 'short' }).format(date);
  if (window.earliest === window.latest)
    return `${start.getDate()} ${month(start)}`;
  if (start.getMonth() === end.getMonth() && start.getFullYear() === end.getFullYear())
    return `${start.getDate()}–${end.getDate()} ${month(end)}`;
  return `${start.getDate()} ${month(start)} – ${end.getDate()} ${month(end)}`;
}

/** The dates chip summarises departure and, for round trips, the return. */
export function formatTripDates(state: TripState): string | null {
  const departure = state.departure.value;
  if (!departure) return null;
  const back = state.return.value;
  if (back && state.trip_type.value !== 'one_way') {
    return formatDateWindow({
      earliest: departure.earliest,
      latest: back.latest,
    });
  }
  return formatDateWindow(departure);
}

export function formatTravellers(count: number | null): string | null {
  if (count === null) return null;
  return `${count} ${count === 1 ? 'traveller' : 'travellers'}`;
}

/** The trip budget as a total, expanding a per-person budget if needed. */
export function tripBudgetTotal(state: TripState): number | null {
  const budget = state.budget.value;
  if (!budget) return null;
  if (budget.basis === 'trip_total') return budget.amount;
  return budget.amount * (state.travelers.value ?? 1);
}

/**
 * "Thu 20." – English weekday label for the bottom day timeline, matching the
 * Penpot reference. The day offset starts at 0 for the departure date.
 */
export function dayTabLabel(departure: string | null, offset: number): string {
  if (!departure) return `Day`;
  const date = parseDay(departure);
  if (Number.isNaN(date.getTime())) return `Day`;
  date.setDate(date.getDate() + offset);
  const weekday = new Intl.DateTimeFormat('en-GB', {
    weekday: 'short',
  }).format(date);
  return `${weekday} ${date.getDate()}.`;
}

/** 85 → "85,00 €": an amount without "per person" or "total". */
export function formatAmount(amount: number, currency: string) {
  try {
    return new Intl.NumberFormat('de-DE', { style: 'currency', currency }).format(amount);
  } catch {
    // Unknown currency code.
    return `${amount} ${currency}`;
  }
}

/**
 * "300 €" or "300,50 €": a budget drops the cents when it has none, as in the
 * Penpot design. Any real cent part keeps two decimal places.
 */
export function formatBudgetAmount(amount: number, currency: string) {
  const whole = Number.isInteger(amount);
  try {
    return new Intl.NumberFormat('de-DE', {
      style: 'currency',
      currency,
      minimumFractionDigits: whole ? 0 : 2,
      maximumFractionDigits: whole ? 0 : 2,
    }).format(amount);
  } catch {
    return `${amount} ${currency}`;
  }
}
