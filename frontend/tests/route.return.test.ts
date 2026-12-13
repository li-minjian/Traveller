import { describe, expect, it } from 'vitest';
import type { DayItem, DayWay, StoredRoute, TripItinerary, TripLeg, TripStop } from '../src/api/client';
import { routeFromItinerary, routeSteps, stepIdsOf } from '../src/features/chat/route';

// A round trip Berlin ⇄ Lisbon from 20.05. to 27.05.2027 with both addresses,
// a picked hotel, and a day with an appointment, a restaurant and the ways
// between them.

const ber = { name: 'Flughafen Berlin Brandenburg', code: 'BER', latitude: 52.3647, longitude: 13.5096 };
const lis = { name: 'Aeroporto de Lisboa', code: 'LIS', latitude: 38.769, longitude: -9.1284 };
const home = { name: 'Florastraße 10', code: null, latitude: 52.5672, longitude: 13.4052 };
const hotel = { name: 'Hotel do Chiado', code: null, latitude: 38.7108, longitude: -9.1392 };
const congress = { name: 'Kongresszentrum', code: null, latitude: 38.7008, longitude: -9.1825 };
const fish = { name: 'Aqui há Peixe', code: null, latitude: 38.712, longitude: -9.142 };

function leg(mode: TripLeg['mode'], origin: TripStop, destination: TripStop, departure: string, arrival: string, number: string | null = null): TripLeg {
  return {
    mode,
    vehicle: mode === 'transit' ? 'bus' : null,
    origin,
    destination,
    departure,
    arrival,
    operator: null,
    number,
    distance_km: null,
    geometry: mode === 'flight' ? [] : [[origin.latitude, origin.longitude], [destination.latitude, destination.longitude]],
  };
}

function stored(kind: StoredRoute['kind'], mode: StoredRoute['mode'], legs: TripLeg[], extra: Partial<StoredRoute> = {}): StoredRoute {
  const departure = legs[0].departure;
  const arrival = legs[legs.length - 1].arrival;
  return {
    kind,
    state: 'chosen',
    mode,
    journey_id: mode === 'flight' ? 'trip-1' : null,
    is_estimate: false,
    source: mode === 'flight' ? 'flight-service' : 'transitous',
    price: mode === 'flight' ? { amount: 120, currency: 'EUR', basis: 'per_person' } : null,
    is_price_estimate: false,
    booking_url: null,
    departure,
    arrival,
    duration_minutes: Math.round((Date.parse(arrival) - Date.parse(departure)) / 60_000),
    transfers: 0,
    walk_minutes: 0,
    legs,
    ...extra,
  };
}

const routes: StoredRoute[] = [
  stored('access', 'transit', [leg('transit', home, ber, '2027-05-20T05:10:00+02:00', '2027-05-20T06:00:00+02:00', 'S9')]),
  stored('main', 'flight', [leg('flight', ber, lis, '2027-05-20T08:00:00+02:00', '2027-05-20T11:00:00+01:00', 'TP531')]),
  stored('egress', 'transit', [leg('transit', lis, hotel, '2027-05-20T11:30:00+01:00', '2027-05-20T12:05:00+01:00', 'Vm')]),
  stored('return_access', 'taxi', [leg('taxi', hotel, lis, '2027-05-27T15:30:00+01:00', '2027-05-27T16:00:00+01:00')], {
    is_estimate: true,
    source: 'estimate',
    price: { amount: 18, currency: 'EUR', basis: 'trip_total' },
    is_price_estimate: true,
    contacts: [{ name: 'Uber', phone: null, url: 'https://www.uber.com', kind: 'app' }],
  }),
  stored('return', 'flight', [leg('flight', lis, ber, '2027-05-27T18:00:00+01:00', '2027-05-27T22:30:00+02:00', 'TP532')]),
  stored('return_egress', 'transit', [leg('transit', ber, home, '2027-05-27T23:00:00+02:00', '2027-05-27T23:50:00+02:00', 'S9')]),
];

const items: DayItem[] = [
  {
    date: '2027-05-22',
    start: '10:00',
    end: '18:00',
    kind: 'appointment',
    title: 'Konferenz',
    place: { name: 'Kongresszentrum', coordinates: { latitude: congress.latitude, longitude: congress.longitude } },
  },
  {
    date: '2027-05-22',
    start: '19:00',
    end: '20:30',
    kind: 'restaurant',
    title: 'Aqui há Peixe',
    place: { id: 'osm-N1', name: 'Aqui há Peixe', coordinates: { latitude: fish.latitude, longitude: fish.longitude } },
  },
];

function way(position: number | null, mode: DayWay['mode'], from: TripStop, to: TripStop, departure: string, arrival: string, extra: Partial<DayWay> = {}): DayWay {
  const base = stored('main', mode, [leg(mode === 'walk' ? 'walk' : 'transit', from, to, departure, arrival, mode === 'walk' ? null : '728')]);
  return {
    ...base,
    kind: 'day',
    date: '2027-05-22',
    position,
    from: from === hotel ? 'Hotel do Chiado' : from.name,
    to: to === hotel ? 'Hotel do Chiado' : to.name,
    conflict_minutes: null,
    ...extra,
  };
}

const dayWays: DayWay[] = [
  way(0, 'transit', hotel, congress, '2027-05-22T09:21:00+01:00', '2027-05-22T09:57:00+01:00', { walk_minutes: 9 }),
  way(1, 'transit', congress, fish, '2027-05-22T18:30:00+01:00', '2027-05-22T18:58:00+01:00'),
  way(null, 'walk', fish, hotel, '2027-05-22T20:30:00+01:00', '2027-05-22T20:42:00+01:00', { walk_minutes: 12 }),
];

const itinerary: TripItinerary = {
  status: 'planned',
  title: 'Flughafen Berlin Brandenburg → Aeroporto de Lisboa',
  places: {
    home: { role: 'home', address: 'Florastraße 10', label: 'Florastraße 10, 13187 Berlin', latitude: home.latitude, longitude: home.longitude, source: 'photon' },
    accommodation: {
      role: 'accommodation',
      address: 'Hotel do Chiado',
      label: 'Hotel do Chiado, Rua Nova do Almada 114, Lisboa',
      latitude: hotel.latitude,
      longitude: hotel.longitude,
      source: 'places',
      info: {
        id: 'osm-N301',
        name: 'Hotel do Chiado',
        category: 'hotel',
        stars: 4,
        address: 'Rua Nova do Almada 114, Lisboa',
        phone: '+351 213 256 100',
        website: 'https://example.org/chiado',
        price_url: 'https://www.booking.com/searchresults.html?ss=Hotel+do+Chiado',
      },
    },
  },
  modes: { access: 'transit', egress: 'transit', return_access: 'taxi', return_egress: 'transit' },
  routes,
  options: {},
  items,
  day_ways: { '2027-05-22': dayWays },
  airport_buffer_minutes: 120,
  total_price: { amount: 498, currency: 'EUR', basis: 'trip_total', is_estimate: true, unpriced: ['access', 'egress', 'return_egress'] },
};

function plan(overrides: Partial<TripItinerary> = {}) {
  const route = routeFromItinerary({ ...itinerary, ...overrides }, 'Berlin → Lissabon', 2);
  if (!route) throw new Error('no route');
  return route;
}

function day(route: ReturnType<typeof plan>, date: string) {
  const found = route.days.find((candidate) => candidate.date === date);
  if (!found) throw new Error(`no day ${date}`);
  return found;
}

describe('the way back of a round trip', () => {
  it('puts the way to the airport before the flight home and the way home after it', () => {
    const route = plan();
    const last = day(route, '2027-05-27');
    expect(last.label).toBe('Return');
    expect(last.sections.map((section) => section.id)).toEqual(['return_access', 'back', 'return_egress']);
    expect(last.sections.map((section) => section.title)).toEqual([
      'Accommodation → Aeroporto de Lisboa',
      'Flight to Flughafen Berlin Brandenburg',
      'Flughafen Berlin Brandenburg → Home',
    ]);
    const first = day(route, '2027-05-20');
    expect(first.label).toBe('Outbound');
    expect(first.sections.map((section) => section.id)).toEqual(['access', 'out', 'egress', 'stay']);
    // Eight days, every one of them open.
    expect(route.days).toHaveLength(8);
    expect(route.days.every((candidate) => !candidate.locked)).toBe(true);
  });

  it('pins the own places of the user at both ends of each way', () => {
    const steps = routeSteps(plan());
    const role = (id: string) => {
      const step = steps.find((candidate) => candidate.id === id);
      return [step?.from.role ?? null, step?.to.role ?? null];
    };
    expect(role('access-0')).toEqual(['home', null]);
    expect(role('egress-0')).toEqual([null, 'stay']);
    expect(role('return_access-0')).toEqual(['stay', null]);
    expect(role('return_egress-0')).toEqual([null, 'home']);
  });

  it('shows the taxi back with its estimated price and how to get one', () => {
    const [taxi] = day(plan(), '2027-05-27').sections;
    expect(taxi.summary).toBe('Taxi · 30 min · book ahead');
    expect(taxi.badge).toEqual({ text: 'Estimate', tone: 'estimate' });
    expect(taxi.cost).toBe(18);
    expect(taxi.steps[0].detail).toContain('Apps (not in every city): Uber.');
  });

  it('adds up both flights and the ways that have a price', () => {
    const costs = plan().costs;
    // 120 € per person and flight for two, plus the taxi.
    expect(costs).toMatchObject({ flights: 480, ways: 18, total: 498, estimated: true, unpricedWays: true });
  });

  it('says so when a way back could not be planned', () => {
    expect(plan().notes).toEqual(['The price does not include tickets for local transport.']);
    const without = plan({ routes: routes.filter((route) => !route.kind.startsWith('return_')) });
    expect(without.notes).toContain('The way back to the airport could not be planned yet.');
    expect(without.notes).toContain('The way home from the airport could not be planned yet.');
    // Without the addresses the notes for the way there already say what is missing.
    const bare = plan({
      routes: routes.filter((route) => route.mode === 'flight'),
      places: { home: null, accommodation: null },
      day_ways: {},
    });
    expect(bare.notes.filter((note) => note.includes('back') || note.includes('home from'))).toEqual([]);
    expect(bare.notes.some((note) => note.includes('ask it to list places to stay'))).toBe(true);
  });

  it('has no way back for a one-way trip', () => {
    const oneWay = plan({ routes: routes.filter((route) => !route.kind.startsWith('return')) });
    expect(oneWay.days).toHaveLength(3);
    expect(oneWay.notes.some((note) => note.includes('back'))).toBe(false);
  });
});

describe('the ways of a day', () => {
  it('sorts the ways between the entries by their times', () => {
    const planned = day(plan(), '2027-05-22');
    expect(planned.sections.map((section) => section.title)).toEqual([
      'Hotel do Chiado → Kongresszentrum',
      'Konferenz',
      'Kongresszentrum → Aqui há Peixe',
      'Aqui há Peixe',
      'Aqui há Peixe → Hotel do Chiado',
    ]);
    // A day at the destination is not a travel day because it has ways.
    expect(planned.label).toBe('Plans');
    expect(planned.cost).toBeNull();
  });

  it('says how each way is done', () => {
    const [there, , between, , back] = day(plan(), '2027-05-22').sections;
    expect(there.summary).toBe('728 · 36 min · 9 min on foot');
    expect(there.badge).toEqual({ text: 'Timetable', tone: 'data' });
    expect(between.summary).toBe('728 · 28 min');
    expect(back.summary).toBe('On foot · 12 min');
    expect(back.badge).toBeNull();
    expect([there.free, back.free]).toEqual([false, true]);
    expect(there.kind).toBe('ground');
  });

  it('gives every leg a line for the map and an id of its own', () => {
    const route = plan();
    const ids = routeSteps(route).map((step) => step.id);
    expect(new Set(ids).size).toBe(ids.length);
    expect(stepIdsOf(route, 'way-2027-05-22-1')).toEqual(['way-2027-05-22-1-0']);
    const leg = routeSteps(route).find((step) => step.id === 'way-2027-05-22-2-0');
    expect(leg?.kind).toBe('walk');
    expect(leg?.line).toHaveLength(2);
    // A way of a day is no way to an airport: no named pins.
    expect([leg?.from.role, leg?.to.role]).toEqual([undefined, undefined]);
  });

  it('numbers the pins of the places as the plan numbers the day', () => {
    const planned = day(plan(), '2027-05-22');
    const pins = planned.sections.map((section) => (section.item ? section.steps[0].from.pin?.text : null));
    expect(pins).toEqual([null, '2', null, '4', null]);
  });

  it('warns when a way would have to start before the entry before ends', () => {
    const tight = [...dayWays];
    tight[1] = way(1, 'transit', congress, fish, '2027-05-22T17:50:00+01:00', '2027-05-22T18:15:00+01:00', { conflict_minutes: 10 });
    const sections = day(plan({ day_ways: { '2027-05-22': tight } }), '2027-05-22').sections;
    const between = sections.find((section) => section.title === 'Kongresszentrum → Aqui há Peixe');
    expect(between?.warning).toBe('You would have to leave 10 min before the entry before this one ends.');
    expect(sections.filter((section) => section.warning)).toHaveLength(1);
  });

  it('marks an estimated way', () => {
    const guessed = [way(0, 'walk', hotel, congress, '2027-05-22T09:15:00+01:00', '2027-05-22T10:00:00+01:00', { is_estimate: true })];
    const [there] = day(plan({ day_ways: { '2027-05-22': guessed } }), '2027-05-22').sections;
    expect(there.badge).toEqual({ text: 'Estimate', tone: 'estimate' });
    expect(there.steps[0].detail).toBe('Time estimated from the distance');
  });

  it('does not count a walk as a way without a price', () => {
    const onFoot = plan({
      routes: routes.filter((route) => route.mode === 'flight'),
      day_ways: { '2027-05-22': [dayWays[2]] },
    });
    expect(onFoot.costs?.unpricedWays).toBe(false);
    expect(plan({ routes: routes.filter((route) => route.mode === 'flight') }).costs?.unpricedWays).toBe(true);
  });

  it('works without any ways', () => {
    const planned = day(plan({ day_ways: undefined }), '2027-05-22');
    expect(planned.sections.map((section) => section.title)).toEqual(['Konferenz', 'Aqui há Peixe']);
  });
});

describe('an accommodation picked from a list', () => {
  it('shows its name, what is known about it, and where to look further', () => {
    const stay = day(plan(), '2027-05-20').sections.find((section) => section.id === 'stay');
    expect(stay?.title).toBe('Hotel do Chiado');
    expect(stay?.summary).toBe('Hotel · 4 stars · Rua Nova do Almada 114, Lisboa · +351 213 256 100');
    expect(stay?.badge).toEqual({ text: 'Picked from the list', tone: 'user' });
    expect(stay?.links).toEqual([
      { label: 'Website', url: 'https://example.org/chiado' },
      { label: 'Check prices', url: 'https://www.booking.com/searchresults.html?ss=Hotel+do+Chiado' },
    ]);
    expect(stay?.price).toBeNull();
    expect(stay?.steps[0].detail).toBeNull();
  });

  it('keeps the old look for an address the user typed', () => {
    const typed = plan({
      places: {
        ...itinerary.places,
        accommodation: { role: 'accommodation', address: 'Rua Augusta 10', label: 'Rua Augusta 10, 1100-053 Lisboa', latitude: 38.7103, longitude: -9.1369, source: 'photon', info: {} },
      },
    });
    const stay = day(typed, '2027-05-20').sections.find((section) => section.id === 'stay');
    expect([stay?.title, stay?.summary]).toEqual(['Rua Augusta 10, 1100-053 Lisboa', 'Your accommodation']);
    expect(stay?.badge).toEqual({ text: 'Entered by you', tone: 'user' });
    expect(stay?.links).toBeUndefined();
    expect(stay?.steps[0].detail).toBe('You wrote: Rua Augusta 10');
  });
});
