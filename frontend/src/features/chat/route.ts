import type {
  DayItem,
  DayWay,
  FlightPart,
  Journey,
  Leg,
  Money,
  Stop,
  StoredRoute,
  TripItinerary,
  TripLeg,
  TripStop,
} from '../../api/client';
import { placeKind, placeStars } from './placeText';

/**
 * A connection from the search result as a step-by-step route: when to be at
 * the airport, each flight, each change. The steps carry coordinates so the
 * map can draw them. Everything is derived from the journey the backend sent;
 * no time or price is invented here except the airport buffer below.
 */

/** How long before departure the traveller should be at the airport. */
export const AIRPORT_BUFFER_MINUTES = 120;

export type RoutePoint = {
  lat: number;
  lng: number;
  name: string;
  code: string | null;
  /** The user's own places get a named pin on the map. */
  role?: 'home' | 'stay';
  /** A place of a day: its number in the plan and the colour of its kind. */
  pin?: { text: string; color: string };
};

export type RouteStep = {
  id: string;
  kind:
    | 'airport'
    | 'flight'
    | 'change'
    | 'walk'
    | 'transit'
    | 'taxi'
    | 'car'
    | 'stay'
    | 'place';
  title: string;
  detail: string | null;
  /** ISO local times with offset, as in the search result. */
  start: string;
  end: string;
  from: RoutePoint;
  to: RoutePoint;
  /** The line on the map for a way on the ground; flights are drawn as arcs. */
  line?: [number, number][];
  /** True if the times are estimated from the distance. */
  estimated?: boolean;
};

/** What a section is, for its colour and icon. */
export type SectionKind = 'ground' | 'flight' | 'stay' | 'sight' | 'food' | 'event';

/** The colour of the numbers of a day, the same in the plan and on the map. */
export const NUMBER_COLOR = '#0d3b2c';
/** The blue of what is not an entry yet: hints on the timeline and open ideas. */
export const INFO_COLOR = '#1d5fa8';

/** What a click on a hint does. */
export type HintAction =
  /** The answer is something only the user knows: the chat input gets the focus. */
  | { kind: 'write'; label: string }
  /** A sentence the user could have typed; it is sent as their message. */
  | { kind: 'say'; label: string; text: string }
  /** This day starts ("start") or ends ("end") at the accommodation. */
  | { kind: 'day_end'; label: string; date: string; end: 'start' | 'end' };

/**
 * Something that is not planned, shown on the timeline where it belongs:
 * an info sign instead of a number. Nothing is assumed in its place.
 */
export type DayHint = {
  id: string;
  /** The section the hint stands above; null: at the end of the day. */
  before: string | null;
  title: string;
  text: string | null;
  actions: HintAction[];
};

/**
 * One numbered entry of a day: the way to the airport, the flight, the way
 * to the accommodation, the accommodation. Its steps are the single legs.
 */
export type RouteSection = {
  /** 'access' | 'out' | 'egress' | 'stay' | 'back' */
  id: string;
  kind: SectionKind;
  title: string;
  summary: string | null;
  badge: { text: string; tone: 'data' | 'estimate' | 'user' | 'preview' } | null;
  start: string;
  end: string;
  /** The price as the data source gave it, e.g. per person. */
  price: Money | null;
  /** The same for all travellers together; null if there is no price. */
  cost: number | null;
  steps: RouteStep[];
  /** For a sight, a restaurant or an appointment: what is known about the place. */
  item?: DayItem;
  /** True if the user gave no time for it. */
  untimed?: boolean;
  /** Something the user should know about this entry, e.g. a way that starts too early. */
  warning?: string;
  /** Links that belong to the entry, e.g. the web site of the accommodation. */
  links?: { label: string; url: string }[];
  /** True for a way that never has a price: on foot. */
  free?: boolean;
};

export type RouteDay = {
  /** YYYY-MM-DD, local date. */
  date: string;
  /** "Ideas": nothing has a time yet, but there are open ideas. */
  label: 'Outbound' | 'Return' | 'Travel day' | 'Free' | 'Plans' | 'Ideas';
  /** Only in a preview: a day between the flights, before a connection is chosen. */
  locked: boolean;
  /** The timeline: everything that has a time. */
  sections: RouteSection[];
  /** Entries of the day without a time: shown apart from the timeline. */
  ideas: RouteSection[];
  /** What is not planned on this day, at its place on the timeline. */
  hints: DayHint[];
  /** All steps of the sections and of the ideas, in order. */
  steps: RouteStep[];
  /** Everything on this day that has a price, for all travellers. */
  cost: number | null;
};

/** What the trip costs so far, for all travellers together. */
export type TripCosts = {
  currency: string;
  travelers: number;
  flights: number;
  /** Ways to the airport and to the accommodation that have a price. */
  ways: number;
  total: number;
  /** True if a part is a cached or computed price. */
  estimated: boolean;
  /** True if a planned way has no price (public transport has no fares yet). */
  unpricedWays: boolean;
};

export type TripRoute = {
  journeyId: string;
  title: string;
  days: RouteDay[];
  price: Money | null;
  /** True if the price is a cached or table price, not a bookable quote. */
  estimated: boolean;
  bookingUrl: string | null;
  /** True for the invented sample flights. */
  simulated: boolean;
  /** False while the route only previews a search result nobody chose yet. */
  chosen: boolean;
  /** What is still missing or not included. The plan shows the missing parts as hints. */
  notes: string[];
  /** Of the notes, those that belong under the plan and not to a place on a day. */
  footnotes: string[];
  costs: TripCosts | null;
};

function point(stop: Stop | null | undefined, city: string): RoutePoint | null {
  if (!stop?.coordinates) return null;
  return {
    lat: stop.coordinates.latitude,
    lng: stop.coordinates.longitude,
    name: stop.name ?? city,
    code: stop.code ?? null,
  };
}

function label(place: RoutePoint): string {
  return place.code ?? place.name;
}

/** Moves an ISO local time by minutes and keeps its UTC offset. */
export function shiftIso(iso: string, minutes: number): string {
  const offset = iso.slice(19) || 'Z';
  const sign = offset.startsWith('-') ? -1 : 1;
  const offsetMinutes =
    offset === 'Z'
      ? 0
      : sign * (Number(offset.slice(1, 3)) * 60 + Number(offset.slice(4, 6)));
  const local = new Date(
    Date.parse(iso) + (minutes + offsetMinutes) * 60_000,
  );
  return `${local.toISOString().slice(0, 19)}${offset}`;
}

function minutesBetween(start: string, end: string): number {
  return Math.round((Date.parse(end) - Date.parse(start)) / 60_000);
}

function flightDetail(leg: Leg): string | null {
  const parts = [leg.carrier, leg.number].filter(
    (part): part is string => Boolean(part),
  );
  return parts.length > 0 ? parts.join(' · ') : null;
}

function partSteps(part: FlightPart, prefix: string): RouteStep[] | null {
  const steps: RouteStep[] = [];
  let previous: { leg: Leg; to: RoutePoint } | null = null;
  for (const [index, leg] of part.legs.entries()) {
    const from = point(leg.origin_stop, leg.origin);
    const to = point(leg.destination_stop, leg.destination);
    if (!from || !to) return null;
    if (previous === null) {
      steps.push({
        id: `${prefix}-airport`,
        kind: 'airport',
        title: `Be at ${from.name}`,
        detail: `${AIRPORT_BUFFER_MINUTES / 60} h before departure for check-in and security`,
        start: shiftIso(leg.departure, -AIRPORT_BUFFER_MINUTES),
        end: leg.departure,
        from,
        to: from,
      });
    } else {
      const wait = minutesBetween(previous.leg.arrival, leg.departure);
      steps.push({
        id: `${prefix}-change-${index}`,
        kind: 'change',
        title: `Change at ${from.name}`,
        detail: `${wait} min between flights`,
        start: previous.leg.arrival,
        end: leg.departure,
        from: previous.to,
        to: from,
      });
    }
    steps.push({
      id: `${prefix}-flight-${index}`,
      kind: 'flight',
      title: `Flight ${label(from)} → ${label(to)}`,
      detail: flightDetail(leg),
      start: leg.departure,
      end: leg.arrival,
      from,
      to,
    });
    previous = { leg, to };
  }
  return steps;
}

function groupCost(price: Money | null, travelers: number): number | null {
  if (!price) return null;
  return price.basis === 'per_person' ? price.amount * travelers : price.amount;
}

function minutesText(minutes: number): string {
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return hours > 0 ? `${hours} h ${String(rest).padStart(2, '0')} min` : `${rest} min`;
}

/** A flight with its wait at the airport and its changes as one section. */
function flightSection(
  id: string,
  steps: RouteStep[],
  price: Money | null,
  travelers: number,
  badge: RouteSection['badge'],
): RouteSection {
  const flights = steps.filter((step) => step.kind === 'flight');
  const first = flights[0];
  const last = flights[flights.length - 1];
  const changes = flights.length - 1;
  const parts = [
    changes === 0
      ? 'Direct'
      : `${changes} ${changes === 1 ? 'change' : 'changes'} (${flights
          .slice(0, -1)
          .map((step) => label(step.to))
          .join(', ')})`,
    `${label(first.from)} → ${label(last.to)}`,
    minutesText(minutesBetween(first.start, last.end)),
  ];
  return {
    id,
    kind: 'flight',
    title: `Flight to ${last.to.name}`,
    summary: parts.join(' · '),
    badge,
    start: first.start,
    end: last.end,
    price,
    cost: groupCost(price, travelers),
    steps,
  };
}

const AIRPORT_WAYS = new Set(['access', 'egress', 'return_access', 'return_egress']);

function nextDate(date: string): string {
  const [year, month, day] = date.split('-').map(Number);
  return new Date(Date.UTC(year, month - 1, day + 1)).toISOString().slice(0, 10);
}

/**
 * Every day from the first section to the last, also the days in between
 * that have nothing planned: those are locked.
 */
function buildDays(sections: RouteSection[], open = false): RouteDay[] {
  if (sections.length === 0) return [];
  // A section belongs to the day its first step starts on: a flight shortly
  // after midnight belongs to the evening the traveller goes to the airport.
  const dateOf = (section: RouteSection) =>
    (section.steps[0]?.start ?? section.start).slice(0, 10);
  const dates = sections.map(dateOf).sort();
  const lastDate = dates[dates.length - 1];
  const days: RouteDay[] = [];
  // The limit only guards against a broken date; a trip is not a year long.
  for (let date = dates[0]; date <= lastDate && days.length < 366; date = nextDate(date)) {
    // In the order of the day; a flight after midnight comes last.
    const own = sections
      .filter((section) => dateOf(section) === date)
      .sort((first, second) => first.start.slice(0, 16).localeCompare(second.start.slice(0, 16)));
    // An entry without a time is an idea for the day: it has no place on the timeline.
    const timed = own.filter((section) => !section.untimed);
    const ideas = own.filter((section) => section.untimed);
    const costs = own.map((section) => section.cost).filter((cost) => cost !== null);
    days.push({
      date,
      label: timed.length > 0 ? 'Plans' : ideas.length > 0 ? 'Ideas' : 'Free',
      locked: own.length === 0 && !open,
      sections: timed,
      ideas,
      hints: [],
      steps: [...timed, ...ideas].flatMap((section) => section.steps),
      cost: costs.length > 0 ? costs.reduce((sum, cost) => sum + cost, 0) : null,
    });
  }
  // Flights and the ways to and from an airport make a travel day; the ways
  // between the entries of a day at the destination do not.
  const travels = (section: RouteSection) =>
    section.kind === 'flight' || AIRPORT_WAYS.has(section.id);
  const planned = days.filter((day) => day.sections.some(travels));
  const hasReturn = sections.some((section) => section.id === 'back');
  planned.forEach((day, index) => {
    if (planned.length === 1) day.label = 'Travel day';
    else if (index === 0) day.label = 'Outbound';
    else if (index === planned.length - 1 && hasReturn) day.label = 'Return';
    else day.label = 'Travel day';
  });
  return days;
}

function tripCosts(sections: RouteSection[], travelers: number): TripCosts | null {
  const priced = sections.filter((section) => section.price && section.cost !== null);
  if (priced.length === 0) return null;
  const sum = (kind: SectionKind) =>
    priced
      .filter((section) => section.kind === kind)
      .reduce((total, section) => total + (section.cost ?? 0), 0);
  const flights = sum('flight');
  const ways = sum('ground');
  return {
    currency: priced[0].price?.currency ?? 'EUR',
    travelers,
    flights,
    ways,
    total: flights + ways,
    estimated: priced.some((section) => section.badge?.tone === 'estimate'),
    unpricedWays: sections.some(
      (section) => section.kind === 'ground' && !section.price && !section.free,
    ),
  };
}

/**
 * The day whose entries an answer changed: an entry is new, or has another
 * time. The plan then shows that day, also when the chat was about another
 * one than the day that is open. Null if nothing changed or several days did.
 */
export function dayOfChange(
  before: Pick<TripItinerary, 'items'> | null,
  after: Pick<TripItinerary, 'items'> | null,
): string | null {
  const entry = (item: DayItem) => `${item.date}|${item.title}|${item.start}|${item.end}`;
  const known = new Set((before?.items ?? []).map(entry));
  const days = new Set(
    (after?.items ?? []).filter((item) => !known.has(entry(item))).map((item) => item.date),
  );
  return days.size === 1 ? [...days][0] : null;
}

/** The steps a click on a section or on a single step refers to. */
export function stepIdsOf(route: TripRoute, id: string | null): string[] {
  if (id === null) return [];
  for (const day of route.days) {
    const section = [...day.sections, ...day.ideas].find((candidate) => candidate.id === id);
    if (section) return section.steps.map((step) => step.id);
  }
  return [id];
}

/** The section after `id` on the timeline of a day; null if it is the last one. */
function sectionAfter(day: RouteDay, id: string): string | null {
  const index = day.sections.findIndex((section) => section.id === id);
  return day.sections[index + 1]?.id ?? null;
}

/**
 * What is not planned, at its place on the timeline of its day: a way to or
 * from an airport, a day without plans, and how a day with entries starts and
 * ends. Nothing is assumed about those; the hint says so and offers the answer.
 */
function addHints(days: RouteDay[], itinerary: TripItinerary, kinds: Set<string>): void {
  const dayOf = (id: string) =>
    days.find((day) => day.sections.some((section) => section.id === id));
  const { home, accommodation: stay } = itinerary.places;

  const out = dayOf('out');
  if (out && !kinds.has('access'))
    out.hints.push({
      id: 'hint-access',
      before: 'out',
      title: 'The way to the airport is not planned yet',
      text: home
        ? 'It could not be planned from your address yet.'
        : 'Tell the assistant where you start, and it plans the way to your flight.',
      actions: home ? [] : [{ kind: 'write', label: 'Enter my address' }],
    });
  if (out && !kinds.has('egress'))
    out.hints.push({
      id: 'hint-egress',
      before: sectionAfter(out, 'out'),
      title: stay
        ? 'The way to your accommodation is not planned yet'
        : 'Where you stay is still open',
      text: stay
        ? 'It could not be planned from the airport yet.'
        : 'Tell the assistant your address, or let it list places to stay. The way from the airport is planned then.',
      actions: stay
        ? []
        : [
            { kind: 'write', label: 'Enter my address' },
            { kind: 'say', label: 'Suggest places to stay', text: 'Zeig mir Unterkünfte' },
          ],
    });

  const back = dayOf('back');
  if (back && !kinds.has('return_access'))
    back.hints.push({
      id: 'hint-return-access',
      before: 'back',
      title: 'The way back to the airport is not planned yet',
      text: stay
        ? 'It could not be planned from your accommodation yet.'
        : 'It is planned as soon as the assistant knows where you stay.',
      actions: [],
    });
  if (back && !kinds.has('return_egress'))
    back.hints.push({
      id: 'hint-return-egress',
      before: sectionAfter(back, 'back'),
      title: 'The way home from the airport is not planned yet',
      text: home
        ? 'It could not be planned to your address yet.'
        : 'It is planned as soon as the assistant knows where you start.',
      actions: [],
    });

  for (const day of days) {
    if (day.sections.length === 0) {
      day.hints.push(
        day.ideas.length > 0
          ? {
              id: `hint-untimed-${day.date}`,
              before: null,
              title: 'Nothing has a time yet',
              text: 'Give one of the open ideas below a time: it moves up here, and its ways are planned.',
              actions: [],
            }
          : {
              id: `hint-empty-${day.date}`,
              before: null,
              title: 'Nothing planned for this day yet',
              text: 'Ask the assistant what to see or where to eat, or tell it your own appointments.',
              actions: [
                { kind: 'say', label: 'Suggest sights', text: 'Welche Sehenswürdigkeiten gibt es?' },
                { kind: 'say', label: 'Suggest restaurants', text: 'Welche Restaurants gibt es?' },
              ],
            },
      );
      continue;
    }
    // How a day with entries starts and ends is asked, not assumed.
    const ends = itinerary.day_ends?.[day.date];
    const entries = day.sections.filter((section) => section.item);
    if (!stay || !ends || entries.length === 0) continue;
    const first = entries[0];
    const last = entries[entries.length - 1];
    if (ends.start !== 'stay')
      day.hints.push({
        id: `hint-start-${day.date}`,
        before: first.id,
        title: `How you get to ${first.title} is open`,
        text: 'Nothing is assumed here. Do you start from your accommodation, or from somewhere else?',
        actions: [
          { kind: 'day_end', label: 'From my accommodation', date: day.date, end: 'start' },
          { kind: 'write', label: 'Somewhere else' },
        ],
      });
    if (ends.end !== 'stay')
      day.hints.push({
        id: `hint-end-${day.date}`,
        before: sectionAfter(day, last.id),
        title: `What comes after ${last.title} is open`,
        text: 'Back to your accommodation, on to another place, or something to eat nearby? Tell the assistant.',
        actions: [
          { kind: 'day_end', label: 'Back to my accommodation', date: day.date, end: 'end' },
          {
            kind: 'say',
            label: 'Restaurants nearby',
            text: `Welche Restaurants gibt es in der Nähe von ${last.title}?`,
          },
        ],
      });
  }
}

/** The route of a journey, or null if its legs carry no coordinates. */
export function routeFromJourney(journey: Journey, travelers = 1): TripRoute | null {
  const outbound = partSteps(journey, 'out');
  if (!outbound || outbound.length === 0) return null;
  const inbound = journey.inbound ? partSteps(journey.inbound, 'back') : [];
  if (!inbound) return null;

  const offers = [...journey.offers, ...(journey.inbound?.offers ?? [])];
  const badge: RouteSection['badge'] = { text: 'Preview', tone: 'preview' };
  const sections = [flightSection('out', outbound, journey.price, travelers, badge)];
  if (inbound.length > 0)
    sections.push(
      flightSection('back', inbound, journey.inbound?.price ?? null, travelers, badge),
    );
  const days = buildDays(sections);
  const preview = 'This is a preview. Choose a connection to plan the way to the airport.';
  days[0]?.hints.push({
    id: 'hint-preview',
    before: null,
    title: 'This is a preview',
    text: 'Choose a connection in the chat. The way to the airport is planned after that.',
    actions: [],
  });
  const first = journey.legs[0];
  const last = journey.legs.at(-1);
  return {
    journeyId: journey.id,
    title: first && last ? `${first.origin} → ${last.destination}` : 'Your trip',
    days,
    price: journey.total_price ?? journey.price,
    estimated: offers.some((offer) => offer.is_price_estimate === true),
    bookingUrl: offers.find((offer) => offer.booking_url)?.booking_url ?? null,
    simulated: offers.some((offer) => offer.provider === 'dummy'),
    chosen: false,
    notes: [preview],
    footnotes: [],
    costs: tripCosts(sections, travelers),
  };
}

const VEHICLES: Record<string, string> = {
  subway: 'Underground',
  metro: 'Underground',
  tram: 'Tram',
  bus: 'Bus',
  coach: 'Coach',
  suburban: 'Suburban train',
  regional_rail: 'Regional train',
  regional_fast_rail: 'Regional train',
  rail: 'Train',
  long_distance: 'Long-distance train',
  highspeed_rail: 'High-speed train',
  ferry: 'Ferry',
};

function stopPoint(stop: TripStop, role?: RoutePoint['role']): RoutePoint {
  return {
    lat: stop.latitude,
    lng: stop.longitude,
    name: stop.name,
    code: stop.code,
    ...(role ? { role } : {}),
  };
}

function groundTitle(leg: TripLeg): string {
  const to = leg.destination.name;
  if (leg.mode === 'walk') return `Walk to ${to}`;
  if (leg.mode === 'taxi') return `Taxi to ${to}`;
  if (leg.mode === 'car') return `Drive to ${to}`;
  const what =
    leg.number ?? VEHICLES[leg.vehicle ?? ''] ?? 'Public transport';
  return `${what} to ${to}`;
}

/** "Book ahead: Taxi Berlin 030 20 20 20. Apps (not in every city): Uber, Bolt." */
function taxiContacts(route: StoredRoute): string {
  const contacts = route.contacts ?? [];
  const local = contacts
    .filter((contact) => contact.kind === 'local')
    .map((contact) => [contact.name, contact.phone].filter(Boolean).join(' '));
  const apps = contacts
    .filter((contact) => contact.kind === 'app')
    .map((contact) => contact.name);
  const parts = ['Book ahead' + (local.length > 0 ? `: ${local.join(', ')}.` : '.')];
  if (apps.length > 0) parts.push(`Apps (not in every city): ${apps.join(', ')}.`);
  return parts.join(' ');
}

function groundDetail(leg: TripLeg, route: StoredRoute | DayWay): string | null {
  if (route.mode === 'taxi' && route.kind !== 'day')
    return `Time estimated from the distance. ${taxiContacts(route)}`;
  if (route.is_estimate)
    return route.mode === 'transit'
      ? 'No timetable found: time estimated from the distance'
      : 'Time estimated from the distance';
  if (leg.mode !== 'transit') return null;
  const parts = [
    leg.number ? VEHICLES[leg.vehicle ?? ''] : null,
    leg.operator,
  ].filter((part): part is string => Boolean(part));
  return parts.length > 0 ? parts.join(' · ') : null;
}

/** Which of the user's own places a way on the ground starts and ends at. */
const WAY_ENDS: Record<string, { from?: RoutePoint['role']; to?: RoutePoint['role'] }> = {
  access: { from: 'home' },
  egress: { to: 'stay' },
  return_access: { from: 'stay' },
  return_egress: { to: 'home' },
};

/** The steps of a way on the ground: to or from an airport, or between two places of a day. */
function groundSteps(route: StoredRoute | DayWay, id: string = route.kind): RouteStep[] {
  const last = route.legs.length - 1;
  const ends = WAY_ENDS[route.kind] ?? {};
  return route.legs.map((leg, index) => ({
    id: `${id}-${index}`,
    kind: leg.mode === 'flight' ? ('transit' as const) : leg.mode,
    title: groundTitle(leg),
    detail: groundDetail(leg, route),
    start: leg.departure,
    end: leg.arrival,
    from: stopPoint(leg.origin, index === 0 ? ends.from : undefined),
    to: stopPoint(leg.destination, index === last ? ends.to : undefined),
    line: leg.geometry,
    estimated: route.is_estimate,
  }));
}

/** The steps of a stored flight route: be at the airport, flights, changes. */
function flightSteps(route: StoredRoute, buffer: number): RouteStep[] {
  const steps: RouteStep[] = [];
  const prefix = route.kind === 'return' ? 'back' : 'out';
  route.legs.forEach((leg, index) => {
    const from = stopPoint(leg.origin);
    const to = stopPoint(leg.destination);
    const previous = route.legs[index - 1];
    if (!previous) {
      steps.push({
        id: `${prefix}-airport`,
        kind: 'airport',
        title: `Be at ${from.name}`,
        detail: `${buffer / 60} h before departure for check-in and security`,
        start: shiftIso(leg.departure, -buffer),
        end: leg.departure,
        from,
        to: from,
      });
    } else {
      steps.push({
        id: `${prefix}-change-${index}`,
        kind: 'change',
        title: `Change at ${from.name}`,
        detail: `${minutesBetween(previous.arrival, leg.departure)} min between flights`,
        start: previous.arrival,
        end: leg.departure,
        from: stopPoint(previous.destination),
        to: from,
      });
    }
    const parts = [leg.operator, leg.number].filter(
      (part): part is string => Boolean(part),
    );
    steps.push({
      id: `${prefix}-flight-${index}`,
      kind: 'flight',
      title: `Flight ${label(from)} → ${label(to)}`,
      detail: parts.length > 0 ? parts.join(' · ') : null,
      start: leg.departure,
      end: leg.arrival,
      from,
      to,
      // A flight service may provide the actual track; when it does, the map
      // draws it instead of the great-circle fallback.
      line: leg.geometry.length > 1 ? leg.geometry : undefined,
    });
  });
  return steps;
}

/**
 * The stored trip from door to door as steps: way to the airport, flight,
 * way to the accommodation. Null until a connection is chosen. `title`
 * replaces the airport names, e.g. "Berlin → Lissabon".
 */
/** An entry of a day (sight, restaurant, appointment) as a section with its place. */
function itemSection(item: DayItem, index: number): RouteSection {
  const kind: SectionKind =
    item.kind === 'restaurant' ? 'food' : item.kind === 'sight' ? 'sight' : 'event';
  // Local times without an offset; an entry without a time sorts last.
  const start = `${item.date}T${item.start ?? '99:99'}:00`;
  const end = item.end ? `${item.date}T${item.end}:00` : start;
  const place = item.place ?? {};
  const coordinates = place.coordinates;
  const point: RoutePoint | null = coordinates
    ? {
        lat: coordinates.latitude,
        lng: coordinates.longitude,
        name: place.name ?? item.title,
        code: null,
      }
    : null;
  const parts: string[] = [];
  if (item.kind !== 'appointment') parts.push(placeKind({ ...place, kind: item.kind }));
  // The address search often answers with "Name, street, city": the name once is enough.
  else if (place.name && place.name !== item.title && !place.address?.startsWith(place.name))
    parts.push(place.name);
  if (place.address) parts.push(place.address);
  return {
    id: `item-${index}`,
    kind,
    title: item.title,
    summary: parts.length > 0 ? parts.join(' · ') : null,
    badge: item.kind === 'appointment' ? { text: 'Your appointment', tone: 'user' } : null,
    start,
    end,
    price: null,
    cost: null,
    steps: point
      ? [
          {
            id: `item-${index}-0`,
            kind: 'place',
            title: item.title,
            detail: null,
            start,
            end,
            from: point,
            to: point,
          },
        ]
      : [],
    item,
    untimed: item.start === null,
    // On the timeline, but nowhere on the map: no way can lead there.
    ...(point === null && item.start !== null
      ? { warning: 'Where this is, is not known, so no way is planned to it. Tell the assistant the address.' }
      : {}),
  };
}

/** "M10 → S9 · 48 min · 1 change · 10 min on foot", "Taxi · 30 min · book ahead", "On foot · 12 min". */
function waySummary(route: StoredRoute | DayWay): string {
  const lines = route.legs
    .filter((leg) => leg.mode === 'transit')
    .map((leg) => leg.number ?? VEHICLES[leg.vehicle ?? ''] ?? 'Public transport');
  const parts: string[] = [];
  if (route.mode === 'taxi') parts.push('Taxi');
  else if (route.mode === 'car') parts.push('Own car');
  else if (route.mode === 'walk') parts.push('On foot');
  else if (lines.length > 0) parts.push(lines.join(' → '));
  else parts.push('Public transport');
  parts.push(minutesText(route.duration_minutes));
  if (route.mode === 'transit' && !route.is_estimate) {
    if (route.transfers > 0)
      parts.push(`${route.transfers} ${route.transfers === 1 ? 'change' : 'changes'}`);
    if (route.walk_minutes > 0) parts.push(`${route.walk_minutes} min on foot`);
  }
  if (route.mode === 'taxi') parts.push('book ahead');
  return parts.join(' · ');
}

/** A way between two entries of a day, or from and to the accommodation, as one section. */
function dayWaySection(way: DayWay, index: number): RouteSection {
  const id = `way-${way.date}-${index}`;
  return {
    id,
    kind: 'ground',
    title: `${way.from} → ${way.to}`,
    summary: waySummary(way),
    badge: way.is_estimate
      ? { text: 'Estimate', tone: 'estimate' }
      : way.mode === 'walk'
        ? null
        : { text: 'Timetable', tone: 'data' },
    start: way.departure,
    end: way.arrival,
    price: null,
    cost: null,
    steps: groundSteps(way, id),
    free: way.mode === 'walk',
    ...(way.conflict_minutes
      ? {
          warning: `You would have to leave ${way.conflict_minutes} min before the entry before this one ends.`,
        }
      : {}),
  };
}

/** "A", "B", … for the open ideas of a day: letters, because numbers are the timeline. */
export function ideaLetter(index: number): string {
  return String.fromCharCode(65 + (index % 26));
}

/** A way on the ground as one section: "Home → airport" with its legs. */
function groundSection(route: StoredRoute, travelers: number): RouteSection {
  const steps = groundSteps(route);
  const first = steps[0];
  const last = steps[steps.length - 1];
  const titles: Record<string, string> = {
    access: `Home → ${last.to.name}`,
    egress: `${first.from.name} → Accommodation`,
    return_access: `Accommodation → ${last.to.name}`,
    return_egress: `${first.from.name} → Home`,
  };
  return {
    id: route.kind,
    kind: 'ground',
    title: titles[route.kind] ?? `${first.from.name} → ${last.to.name}`,
    summary: waySummary(route),
    badge: route.is_estimate
      ? { text: 'Estimate', tone: 'estimate' }
      : { text: 'Timetable', tone: 'data' },
    start: route.departure,
    end: route.arrival,
    price: route.price,
    cost: groupCost(route.price, travelers),
    steps,
  };
}

export function routeFromItinerary(
  itinerary: TripItinerary,
  title?: string | null,
  travelers = 1,
): TripRoute | null {
  const usable = itinerary.routes.filter(
    (route) => route.state === 'chosen' && route.legs.length > 0,
  );
  const main = usable.find((route) => route.kind === 'main');
  if (!main) return null;

  const sections: RouteSection[] = [];
  for (const route of usable) {
    if (route.mode !== 'flight') {
      sections.push(groundSection(route, travelers));
      continue;
    }
    const badge: RouteSection['badge'] =
      route.source === 'dummy'
        ? { text: 'Simulated flight', tone: 'preview' }
        : route.is_price_estimate
          ? { text: 'Estimated price', tone: 'estimate' }
          : { text: 'Price from service', tone: 'data' };
    sections.push(
      flightSection(
        route.kind === 'return' ? 'back' : 'out',
        flightSteps(route, itinerary.airport_buffer_minutes),
        route.price,
        travelers,
        badge,
      ),
    );
  }
  // Where the outbound day ends: the accommodation, once the user named it.
  const stay = itinerary.places.accommodation;
  if (stay) {
    const egress = usable.find((route) => route.kind === 'egress');
    const arrival = egress?.arrival ?? main.arrival;
    const place: RoutePoint = {
      lat: stay.latitude,
      lng: stay.longitude,
      name: stay.label,
      code: null,
      role: 'stay',
    };
    // Picked from a list of the assistant: its name, what it is, and where to look further.
    const info = stay.info ?? {};
    const picked = Boolean(info.name);
    const facts = [
      picked ? placeKind({ ...info, kind: 'accommodation', stars: null }) : null,
      placeStars(info.stars),
      picked ? info.address : null,
      info.phone,
    ].filter((fact): fact is string => Boolean(fact));
    const links = [
      info.website ? { label: 'Website', url: info.website } : null,
      info.price_url ? { label: 'Check prices', url: info.price_url } : null,
    ].filter((link): link is { label: string; url: string } => link !== null);
    const section: RouteSection = {
      id: 'stay',
      kind: 'stay',
      title: info.name ?? stay.label,
      summary: facts.length > 0 ? facts.join(' · ') : 'Your accommodation',
      badge: picked
        ? { text: 'Picked from the list', tone: 'user' }
        : { text: 'Entered by you', tone: 'user' },
      ...(links.length > 0 ? { links } : {}),
      start: arrival,
      end: arrival,
      price: null,
      cost: null,
      steps: [
        {
          id: 'stay-0',
          kind: 'stay',
          title: 'Arrive at your accommodation',
          detail: picked || stay.address === stay.label ? null : `You wrote: ${stay.address}`,
          start: arrival,
          end: arrival,
          from: place,
          to: place,
        },
      ],
    };
    const after = sections.findIndex((candidate) => candidate.id === 'back');
    sections.splice(after === -1 ? sections.length : after, 0, section);
  }
  (itinerary.items ?? []).forEach((item, index) => sections.push(itemSection(item, index)));
  // The ways between the entries of a day; they sort into the day by their times.
  for (const ways of Object.values(itinerary.day_ways ?? {}))
    ways.forEach((way, index) => {
      if (way.legs.length > 0) sections.push(dayWaySection(way, index));
    });
  // A chosen trip has no locked days: every day of the stay can be planned.
  const days = buildDays(sections, true);
  // The pin of a place on the map carries its number in the plan of its day;
  // an open idea carries its letter, in the blue of the ideas.
  for (const day of days) {
    day.sections.forEach((section, index) => {
      if (section.item && section.steps[0])
        section.steps[0].from.pin = {
          text: String(index + 1),
          color: NUMBER_COLOR,
        };
    });
    day.ideas.forEach((section, index) => {
      if (section.steps[0])
        section.steps[0].from.pin = { text: ideaLetter(index), color: INFO_COLOR };
    });
  }

  const kinds = new Set(usable.map((route) => route.kind));
  addHints(days, itinerary, kinds);
  const notes: string[] = [];
  if (!kinds.has('access'))
    notes.push(
      itinerary.places.home
        ? 'The way to the airport could not be planned yet.'
        : 'The way to the airport is missing: tell the assistant where you start.',
    );
  if (!kinds.has('egress'))
    notes.push(
      itinerary.places.accommodation
        ? 'The way to your accommodation could not be planned yet.'
        : 'The way to your accommodation is missing: tell the assistant where you stay, or ask it to list places to stay.',
    );
  // The same addresses give the ways back; a note of their own only if those failed.
  if (kinds.has('return')) {
    if (itinerary.places.accommodation && !kinds.has('return_access'))
      notes.push('The way back to the airport could not be planned yet.');
    if (itinerary.places.home && !kinds.has('return_egress'))
      notes.push('The way home from the airport could not be planned yet.');
  }
  const total = itinerary.total_price;
  const footnotes: string[] = [];
  if (total && total.unpriced.some((kind) => kinds.has(kind)))
    footnotes.push('The price does not include tickets for local transport.');
  notes.push(...footnotes);

  return {
    journeyId: main.journey_id ?? 'trip',
    title: title ?? itinerary.title ?? 'Your trip',
    days,
    price: total
      ? { amount: total.amount, currency: total.currency, basis: total.basis }
      : null,
    estimated: total?.is_estimate ?? false,
    bookingUrl: main.booking_url,
    simulated: main.source === 'dummy',
    chosen: true,
    notes,
    footnotes,
    costs: tripCosts(sections, travelers),
  };
}

export function routeSteps(route: TripRoute): RouteStep[] {
  return route.days.flatMap((day) => day.steps);
}

/**
 * Points along the great circle between two places, so a flight is drawn as
 * the curve an aircraft roughly follows instead of a straight line.
 */
export function greatCircle(
  from: RoutePoint,
  to: RoutePoint,
  segments = 48,
): [number, number][] {
  const rad = (value: number) => (value * Math.PI) / 180;
  const deg = (value: number) => (value * 180) / Math.PI;
  const [lat1, lng1, lat2, lng2] = [from.lat, from.lng, to.lat, to.lng].map(rad);
  const angle =
    2 *
    Math.asin(
      Math.sqrt(
        Math.sin((lat2 - lat1) / 2) ** 2 +
          Math.cos(lat1) * Math.cos(lat2) * Math.sin((lng2 - lng1) / 2) ** 2,
      ),
    );
  if (angle === 0) return [[from.lat, from.lng]];
  const points: [number, number][] = [];
  for (let step = 0; step <= segments; step += 1) {
    const fraction = step / segments;
    const a = Math.sin((1 - fraction) * angle) / Math.sin(angle);
    const b = Math.sin(fraction * angle) / Math.sin(angle);
    const x = a * Math.cos(lat1) * Math.cos(lng1) + b * Math.cos(lat2) * Math.cos(lng2);
    const y = a * Math.cos(lat1) * Math.sin(lng1) + b * Math.cos(lat2) * Math.sin(lng2);
    const z = a * Math.sin(lat1) + b * Math.sin(lat2);
    points.push([deg(Math.atan2(z, Math.hypot(x, y))), deg(Math.atan2(y, x))]);
  }
  return points;
}
