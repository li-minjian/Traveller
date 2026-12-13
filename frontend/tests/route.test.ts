import { describe, expect, it } from 'vitest';
import type { Journey, Leg, StoredRoute, TripItinerary } from '../src/api/client';
import { plannedItinerary, withHome } from '../src/mocks/itinerary';
import {
  dayOfChange,
  greatCircle,
  routeFromItinerary,
  routeFromJourney,
  stepIdsOf,
  routeSteps,
  shiftIso,
} from '../src/features/chat/route';

const ber = {
  name: 'Berlin Brandenburg Airport',
  code: 'BER',
  coordinates: { latitude: 52.3667, longitude: 13.5033 },
};
const fra = {
  name: 'Frankfurt Airport',
  code: 'FRA',
  coordinates: { latitude: 50.0379, longitude: 8.5622 },
};
const lis = {
  name: 'Lisbon Airport',
  code: 'LIS',
  coordinates: { latitude: 38.7742, longitude: -9.1342 },
};

function leg(overrides: Partial<Leg>): Leg {
  return {
    mode: 'flight',
    origin: 'Berlin',
    destination: 'Lissabon',
    departure: '2027-05-20T06:10:00+02:00',
    arrival: '2027-05-20T09:05:00+01:00',
    carrier: 'TAP Air Portugal',
    number: 'TP 535',
    origin_stop: ber,
    destination_stop: lis,
    ...overrides,
  };
}

function journey(legs: Leg[], overrides: Partial<Journey> = {}): Journey {
  const price = { amount: 148, currency: 'EUR', basis: 'per_person' as const };
  return {
    id: 'j1',
    legs,
    offers: [
      {
        id: 'o1',
        provider: 'travelpayouts',
        price,
        is_price_estimate: true,
        booking_url: 'https://www.aviasales.com/search/BER2005LIS1',
      },
    ],
    duration_minutes: 235,
    stops: legs.length - 1,
    price,
    inbound: null,
    total_price: price,
    ...overrides,
  };
}

describe('shiftIso', () => {
  it('moves the time and keeps the offset', () => {
    expect(shiftIso('2027-05-20T06:10:00+02:00', -120)).toBe(
      '2027-05-20T04:10:00+02:00',
    );
  });

  it('crosses midnight into the previous day', () => {
    expect(shiftIso('2027-05-20T01:00:00+02:00', -120)).toBe(
      '2027-05-19T23:00:00+02:00',
    );
  });

  it('handles negative offsets and UTC', () => {
    expect(shiftIso('2027-05-20T10:00:00-05:00', 30)).toBe(
      '2027-05-20T10:30:00-05:00',
    );
    expect(shiftIso('2027-05-20T10:00:00Z', 30)).toBe('2027-05-20T10:30:00Z');
  });
});

describe('routeFromJourney', () => {
  it('turns a direct flight into an airport step and a flight step', () => {
    const route = routeFromJourney(journey([leg({})]));
    expect(route?.title).toBe('Berlin → Lissabon');
    expect(route?.estimated).toBe(true);
    expect(route?.simulated).toBe(false);
    expect(route?.bookingUrl).toContain('aviasales.com');
    const steps = routeSteps(route!);
    expect(steps.map((step) => step.kind)).toEqual(['airport', 'flight']);
    expect(steps[0].start).toBe('2027-05-20T04:10:00+02:00');
    expect(steps[0].end).toBe('2027-05-20T06:10:00+02:00');
    expect(steps[1].title).toBe('Flight BER → LIS');
    expect(steps[1].detail).toBe('TAP Air Portugal · TP 535');
    expect(steps[1].to).toEqual({
      lat: 38.7742,
      lng: -9.1342,
      name: 'Lisbon Airport',
      code: 'LIS',
    });
  });

  it('adds a change between two flights', () => {
    const route = routeFromJourney(
      journey([
        leg({
          destination: 'Frankfurt',
          arrival: '2027-05-20T07:20:00+02:00',
          destination_stop: fra,
        }),
        leg({
          origin: 'Frankfurt',
          departure: '2027-05-20T08:05:00+02:00',
          origin_stop: fra,
        }),
      ]),
    );
    const steps = routeSteps(route!);
    expect(steps.map((step) => step.kind)).toEqual([
      'airport',
      'flight',
      'change',
      'flight',
    ]);
    expect(steps[2].title).toBe('Change at Frankfurt Airport');
    expect(steps[2].detail).toBe('45 min between flights');
  });

  it('puts a flight after midnight on the evening before, with locked days in between', () => {
    const back = journey(
      [
        leg({
          origin: 'Lissabon',
          destination: 'Berlin',
          departure: '2027-05-27T00:40:00+01:00',
          arrival: '2027-05-27T05:20:00+02:00',
          origin_stop: lis,
          destination_stop: ber,
        }),
      ],
      { id: 'j2' },
    );
    const route = routeFromJourney(journey([leg({})], { inbound: back }));
    const planned = route?.days.filter((day) => !day.locked) ?? [];
    // Be at the airport at 22:40 on the 26th for the flight at 00:40.
    expect(planned.map((day) => [day.date, day.label])).toEqual([
      ['2027-05-20', 'Outbound'],
      ['2027-05-26', 'Return'],
    ]);
    expect(planned[1].steps.map((step) => step.kind)).toEqual(['airport', 'flight']);
    expect(route?.days).toHaveLength(7);
  });

  it('returns null when a leg has no coordinates', () => {
    expect(
      routeFromJourney(journey([leg({ origin_stop: undefined })])),
    ).toBeNull();
    expect(
      routeFromJourney(
        journey([leg({ destination_stop: { ...lis, coordinates: null } })]),
      ),
    ).toBeNull();
  });

  it('lists every day of a round trip and locks the days in between', () => {
    const there = leg({});
    const back = leg({
      origin: 'Lissabon',
      destination: 'Berlin',
      departure: '2027-05-23T18:00:00+01:00',
      arrival: '2027-05-23T22:45:00+02:00',
      origin_stop: lis,
      destination_stop: ber,
    });
    const round = journey([there]);
    round.inbound = { ...journey([back]), price: { amount: 80, currency: 'EUR', basis: 'per_person' } };
    const route = routeFromJourney(round, 2)!;
    expect(route.days.map((day) => [day.date, day.label, day.locked])).toEqual([
      ['2027-05-20', 'Outbound', false],
      ['2027-05-21', 'Free', true],
      ['2027-05-22', 'Free', true],
      ['2027-05-23', 'Return', false],
    ]);
    expect(route.days[1].sections).toEqual([]);
    expect(route.days[3].sections[0].id).toBe('back');
    expect(route.days[3].cost).toBe(160);
    expect(route.costs?.flights).toBe(route.days[0].cost! + 160);
  });

  it('marks the invented sample flights', () => {
    const sample = journey([leg({})]);
    sample.offers[0].provider = 'dummy';
    expect(routeFromJourney(sample)?.simulated).toBe(true);
  });
});

describe('routeFromItinerary', () => {
  const walk: StoredRoute = {
    kind: 'egress',
    state: 'chosen',
    mode: 'transit',
    journey_id: null,
    is_estimate: false,
    source: 'transitous',
    price: null,
    is_price_estimate: false,
    booking_url: null,
    departure: '2027-05-20T10:05:00+01:00',
    arrival: '2027-05-20T10:40:00+01:00',
    duration_minutes: 35,
    transfers: 0,
    walk_minutes: 10,
    legs: [
      {
        mode: 'walk',
        vehicle: null,
        origin: { name: 'Aeroporto de Lisboa', code: null, latitude: 38.7742, longitude: -9.1342 },
        destination: { name: 'Aeroporto', code: null, latitude: 38.7689, longitude: -9.1284 },
        departure: '2027-05-20T10:05:00+01:00',
        arrival: '2027-05-20T10:15:00+01:00',
        operator: null,
        number: null,
        distance_km: 0.7,
        geometry: [[38.7742, -9.1342], [38.77, -9.13], [38.7689, -9.1284]],
      },
      {
        mode: 'transit',
        vehicle: 'subway',
        origin: { name: 'Aeroporto', code: null, latitude: 38.7689, longitude: -9.1284 },
        destination: { name: 'Rua Augusta 100', code: null, latitude: 38.7101, longitude: -9.1374 },
        departure: '2027-05-20T10:18:00+01:00',
        arrival: '2027-05-20T10:40:00+01:00',
        operator: 'Metropolitano de Lisboa',
        number: 'Vm',
        distance_km: 7.5,
        geometry: [],
      },
    ],
  };

  it('is null until a connection is chosen', () => {
    const empty: TripItinerary = { ...plannedItinerary, status: 'empty', routes: [] };
    expect(routeFromItinerary(empty)).toBeNull();
  });

  it('shows the chosen flight and says what is still missing', () => {
    const route = routeFromItinerary(plannedItinerary, 'Berlin → Lissabon');
    expect(route?.title).toBe('Berlin → Lissabon');
    expect(route?.chosen).toBe(true);
    expect(route?.simulated).toBe(true);
    expect(routeSteps(route!).map((step) => step.id)).toEqual(['out-airport', 'out-flight-0']);
    expect(routeSteps(route!)[0].start).toBe('2027-05-20T04:40:00+02:00');
    expect(route?.price).toEqual({ amount: 189, currency: 'EUR', basis: 'trip_total' });
    expect(route?.notes).toEqual([
      'The way to the airport is missing: tell the assistant where you start.',
      'The way to your accommodation is missing: tell the assistant where you stay, or ask it to list places to stay.',
    ]);
  });

  it('puts the way to the airport before the flight and the way to the stay after it', () => {
    const itinerary = withHome(plannedItinerary, 'Florastraße 10');
    const route = routeFromItinerary({ ...itinerary, routes: [...itinerary.routes, walk] });
    const steps = routeSteps(route!);
    expect(steps.map((step) => step.kind)).toEqual(['transit', 'airport', 'flight', 'walk', 'transit']);
    expect(steps[0]).toMatchObject({
      id: 'access-0',
      title: 'Public transport to Flughafen Berlin Brandenburg',
      detail: 'No timetable found: time estimated from the distance',
      estimated: true,
    });
    expect(steps[0].from.role).toBe('home');
    expect(steps[0].line).toHaveLength(2);
    expect(steps[3].title).toBe('Walk to Aeroporto');
    expect(steps[4]).toMatchObject({
      title: 'Vm to Rua Augusta 100',
      detail: 'Underground · Metropolitano de Lisboa',
    });
    expect(steps[4].to.role).toBe('stay');
    expect(route?.notes).toEqual(['The price does not include tickets for local transport.']);
  });

  it('says how to get a taxi at the taxi step', () => {
    const itinerary = withHome(plannedItinerary, 'Florastraße 10');
    const routes = itinerary.routes.map((route): StoredRoute =>
      route.kind !== 'access'
        ? route
        : {
            ...route,
            mode: 'taxi',
            legs: route.legs.map((leg) => ({ ...leg, mode: 'taxi' as const })),
            contacts: [
              { name: 'Taxi Berlin', phone: '030 20 20 20', url: 'https://www.taxi-berlin.de', kind: 'local' },
              { name: 'Uber', phone: null, url: 'https://www.uber.com', kind: 'app' },
              { name: 'Bolt', phone: null, url: 'https://bolt.eu', kind: 'app' },
            ],
          },
    );
    const [taxi] = routeSteps(routeFromItinerary({ ...itinerary, routes })!);
    expect(taxi.kind).toBe('taxi');
    expect(taxi.title).toBe('Taxi to Flughafen Berlin Brandenburg');
    expect(taxi.detail).toBe(
      'Time estimated from the distance. Book ahead: Taxi Berlin 030 20 20 20. Apps (not in every city): Uber, Bolt.',
    );
    // Without any contact the step still says to book ahead.
    const bare = routes.map((route) => ({ ...route, contacts: undefined }));
    expect(routeSteps(routeFromItinerary({ ...itinerary, routes: bare })!)[0].detail).toBe(
      'Time estimated from the distance. Book ahead.',
    );
  });

  it('groups the legs into numbered sections with the accommodation last', () => {
    const withStay: TripItinerary = {
      ...withHome(plannedItinerary, 'Florastraße 10'),
      places: {
        home: withHome(plannedItinerary, 'Florastraße 10').places.home,
        accommodation: {
          role: 'accommodation',
          address: 'Rua Augusta 100',
          label: 'Rua Augusta 100, Lisboa',
          latitude: 38.7101,
          longitude: -9.1374,
          source: 'photon',
        },
      },
    };
    const route = routeFromItinerary(
      { ...withStay, routes: [...withStay.routes, walk] },
      'Berlin → Lissabon',
      2,
    )!;
    expect(route.days).toHaveLength(1);
    const [day] = route.days;
    expect(day.label).toBe('Travel day');
    expect(day.locked).toBe(false);
    expect(day.sections.map((section) => [section.id, section.kind])).toEqual([
      ['access', 'ground'],
      ['out', 'flight'],
      ['egress', 'ground'],
      ['stay', 'stay'],
    ]);
    expect(day.sections[0]).toMatchObject({
      title: 'Home → Flughafen Berlin Brandenburg',
      summary: 'Public transport · 1 h 00 min',
      badge: { text: 'Estimate', tone: 'estimate' },
      cost: null,
    });
    expect(day.sections[1]).toMatchObject({
      title: 'Flight to Aeroporto de Lisboa',
      summary: 'Direct · BER → LIS · 3 h 55 min',
      cost: 378,
    });
    expect(day.sections[2].summary).toBe('Vm · 35 min · 10 min on foot');
    expect(day.sections[3]).toMatchObject({
      title: 'Rua Augusta 100, Lisboa',
      start: '2027-05-20T10:40:00+01:00',
    });
    // Two travellers at 189 € each; the ways by public transport have no price.
    expect(day.cost).toBe(378);
    expect(route.costs).toEqual({
      currency: 'EUR',
      travelers: 2,
      flights: 378,
      ways: 0,
      total: 378,
      estimated: false,
      unpricedWays: true,
    });
    // A click on a section means all its legs; a click on a leg means that leg.
    expect(stepIdsOf(route, 'out')).toEqual(['out-airport', 'out-flight-0']);
    expect(stepIdsOf(route, 'egress-1')).toEqual(['egress-1']);
    expect(stepIdsOf(route, null)).toEqual([]);
  });

  it('leaves out a way that belongs to an earlier flight', () => {
    const itinerary = withHome(plannedItinerary, 'Florastraße 10');
    const stale = itinerary.routes.map((route) =>
      route.kind === 'access' ? { ...route, state: 'stale' as const } : route,
    );
    const route = routeFromItinerary({ ...itinerary, routes: stale });
    expect(routeSteps(route!).map((step) => step.id)).toEqual(['out-airport', 'out-flight-0']);
    expect(route?.notes[0]).toBe('The way to the airport could not be planned yet.');
  });
});

describe('dayOfChange', () => {
  const castle = {
    date: '2026-12-14', start: null, end: null, kind: 'sight' as const, title: 'Castelo', place: {},
  };
  const dinner = {
    date: '2026-12-15', start: '19:00', end: '20:30', kind: 'restaurant' as const, title: 'Santa', place: {},
  };

  it('names the day of a new entry and of an entry with a new time', () => {
    expect(dayOfChange({ items: [] }, { items: [castle] })).toBe('2026-12-14');
    expect(dayOfChange(null, { items: [castle] })).toBe('2026-12-14');
    const timed = { ...castle, start: '11:00', end: '12:30' };
    expect(dayOfChange({ items: [castle, dinner] }, { items: [timed, dinner] })).toBe('2026-12-14');
  });

  it('stays where it is when nothing was added, or on several days at once', () => {
    expect(dayOfChange({ items: [castle] }, { items: [castle] })).toBeNull();
    // A removed entry leaves the day that is open alone.
    expect(dayOfChange({ items: [castle, dinner] }, { items: [dinner] })).toBeNull();
    expect(dayOfChange({ items: [] }, { items: [castle, dinner] })).toBeNull();
    expect(dayOfChange({ items: [castle] }, null)).toBeNull();
  });
});

describe('greatCircle', () => {
  it('starts and ends at the two places and bends north on a long flight', () => {
    const from = { lat: 52.3667, lng: 13.5033, name: 'BER', code: 'BER' };
    const to = { lat: 40.6413, lng: -73.7781, name: 'JFK', code: 'JFK' };
    const line = greatCircle(from, to, 10);
    expect(line).toHaveLength(11);
    expect(line[0][0]).toBeCloseTo(from.lat, 4);
    expect(line[0][1]).toBeCloseTo(from.lng, 4);
    expect(line[10][0]).toBeCloseTo(to.lat, 4);
    expect(line[10][1]).toBeCloseTo(to.lng, 4);
    expect(Math.max(...line.map(([lat]) => lat))).toBeGreaterThan(from.lat);
  });

  it('returns a single point for identical places', () => {
    const place = { lat: 52.3667, lng: 13.5033, name: 'BER', code: 'BER' };
    expect(greatCircle(place, place)).toEqual([[52.3667, 13.5033]]);
  });
});
