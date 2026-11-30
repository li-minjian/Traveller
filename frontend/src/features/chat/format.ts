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
  return `${amount} ${money.basis === 'per_person' ? 'p. P.' : 'gesamt'}`;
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
 * "Thu 20." – weekday label for the bottom day timeline.
 * The day offset starts at 0 for the departure date.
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

/** "15 OCT" – small date label inside a timeline stop card. */
export function dayCardLabel(
  departure: string | null,
  offset: number,
): string | null {
  if (!departure) return null;
  const date = parseDay(departure);
  if (Number.isNaN(date.getTime())) return null;
  date.setDate(date.getDate() + offset);
  return new Intl.DateTimeFormat('en-GB', {
    day: '2-digit',
    month: 'short',
  })
    .format(date)
    .toUpperCase();
}
