import type { ChatInput, DayEnd, StoredRoute, TripItinerary, WayChoice } from '../api/client';
import { journey } from './journey';

// The stored trip of the mock backend: the sample flight with its airports,
// and a way to the airport once the user said where they start.

const ber = {
  name: 'Flughafen Berlin Brandenburg',
  code: 'BER',
  latitude: 52.3667,
  longitude: 13.5033,
};
const lis = {
  name: 'Aeroporto de Lisboa',
  code: 'LIS',
  latitude: 38.7742,
  longitude: -9.1342,
};
const home = { latitude: 52.5672, longitude: 13.4052 };
const [flight] = journey.legs;

export const emptyItinerary: TripItinerary = {
  status: 'empty',
  title: null,
  places: { home: null, accommodation: null },
  modes: { access: 'transit', egress: 'transit' },
  routes: [],
  options: { access: [], egress: [] },
  items: [],
  day_ends: {},
  way_choices: [],
  airport_buffer_minutes: 120,
  total_price: null,
};

/** The ways to the airport the mock offers once the start address is known. */
export const sampleChoices: WayChoice[] = [
  {
    kind: 'access',
    title: 'Wie möchtest du zum Flughafen kommen?',
    advice: null,
    options: [
      { key: 'option:1', mode: 'transit', label: '07:25–08:10 Uhr · 45 min · ohne Umstieg · S9', chosen: true },
      { key: 'mode:taxi', mode: 'taxi', label: 'Taxi: 07:40–08:10 Uhr · 30 min · etwa 61,00 € insgesamt (geschätzt)', chosen: false },
    ],
  },
];

const main: StoredRoute = {
  kind: 'main',
  state: 'chosen',
  mode: 'flight',
  journey_id: journey.id,
  is_estimate: false,
  source: 'dummy',
  price: journey.price,
  is_price_estimate: false,
  booking_url: null,
  departure: flight.departure,
  arrival: flight.arrival,
  duration_minutes: journey.duration_minutes,
  transfers: 0,
  walk_minutes: 0,
  legs: [
    {
      mode: 'flight',
      vehicle: null,
      origin: ber,
      destination: lis,
      departure: flight.departure,
      arrival: flight.arrival,
      operator: flight.carrier,
      number: flight.number,
      distance_km: null,
      geometry: [],
    },
  ],
};

/** The sample flight, chosen. */
export const plannedItinerary: TripItinerary = {
  ...emptyItinerary,
  status: 'planned',
  title: `${ber.name} → ${lis.name}`,
  routes: [main],
  total_price: { ...journey.price, basis: 'trip_total', is_estimate: false, unpriced: [] },
};

/** The same trip with the user's address and an estimated way to the airport. */
export function withHome(itinerary: TripItinerary, address: string): TripItinerary {
  const access: StoredRoute = {
    kind: 'access',
    state: 'chosen',
    mode: 'transit',
    journey_id: null,
    is_estimate: true,
    source: 'estimate',
    price: null,
    is_price_estimate: false,
    booking_url: null,
    departure: '2027-05-20T03:40:00+02:00',
    arrival: '2027-05-20T04:40:00+02:00',
    duration_minutes: 60,
    transfers: 0,
    walk_minutes: 0,
    legs: [
      {
        mode: 'transit',
        vehicle: null,
        origin: { name: address, code: null, ...home },
        destination: { ...ber, code: null },
        departure: '2027-05-20T03:40:00+02:00',
        arrival: '2027-05-20T04:40:00+02:00',
        operator: null,
        number: null,
        distance_km: 31.2,
        // The mock has no real routing data: only the endpoints are known.
        // The production backend supplies the actual transit geometry.
        geometry: [
          [home.latitude, home.longitude],
          [ber.latitude, ber.longitude],
        ],
      },
    ],
  };
  return {
    ...itinerary,
    places: {
      ...itinerary.places,
      home: { role: 'home', address, label: address, ...home, source: 'dummy' },
    },
    routes: [access, ...itinerary.routes.filter((route) => route.kind !== 'access')],
    // The planned way comes with the other ways to choose from.
    way_choices: sampleChoices,
    total_price: itinerary.total_price && {
      ...itinerary.total_price,
      unpriced: ['access'],
    },
  };
}

/** The same trip with another way to the airport marked as chosen. */
export function withWay(itinerary: TripItinerary, kind: string, key: string): TripItinerary {
  return {
    ...itinerary,
    way_choices: (itinerary.way_choices ?? []).map((choice) =>
      choice.kind === kind
        ? {
            ...choice,
            options: choice.options.map((option) => ({ ...option, chosen: option.key === key })),
          }
        : choice,
    ),
  };
}

/** Where the mock's days of the stay are: the day after the flight. */
export const stayDate = '2027-05-21';

/** For every day with entries: nothing is assumed about its start and end. */
function dayEnds(itinerary: TripItinerary): TripItinerary {
  const known = itinerary.day_ends ?? {};
  const open: { start: DayEnd; end: DayEnd } = { start: 'open', end: 'open' };
  return {
    ...itinerary,
    day_ends: Object.fromEntries(
      [...new Set((itinerary.items ?? []).map((item) => item.date))].map((date) => [
        date,
        known[date] ?? open,
      ]),
    ),
  };
}

/** The same trip with an accommodation the user typed. */
export function withStay(itinerary: TripItinerary, address: string): TripItinerary {
  return {
    ...itinerary,
    places: {
      ...itinerary.places,
      accommodation: {
        role: 'accommodation',
        address,
        label: address,
        latitude: 38.7108,
        longitude: -9.1368,
        source: 'dummy',
      },
    },
  };
}

/** The same trip with a sight on the day after the flight, without a time: an open idea. */
export function withIdea(itinerary: TripItinerary, title: string): TripItinerary {
  return dayEnds({
    ...itinerary,
    items: [
      ...(itinerary.items ?? []),
      {
        date: stayDate,
        start: null,
        end: null,
        kind: 'sight',
        title,
        place: { name: title, coordinates: { latitude: 38.7139, longitude: -9.1335 } },
      },
    ],
  });
}

type PlanFields = NonNullable<ChatInput['fields']>;

/** A click on an entry: it gets a time (and lasts an hour), or it is removed. */
export function withEntry(
  itinerary: TripItinerary,
  entry: NonNullable<PlanFields['entry']>,
): TripItinerary {
  const same = (item: { date: string; title: string }) =>
    item.date === entry.date && item.title === entry.title;
  const items = itinerary.items ?? [];
  if ('remove' in entry) return dayEnds({ ...itinerary, items: items.filter((item) => !same(item)) });
  const end = `${String((Number(entry.start.slice(0, 2)) + 1) % 24).padStart(2, '0')}${entry.start.slice(2)}`;
  return dayEnds({
    ...itinerary,
    items: items.map((item) => (same(item) ? { ...item, start: entry.start, end } : item)),
  });
}

/** A click on a hint: the day starts or ends at the accommodation. */
export function withDayEnds(
  itinerary: TripItinerary,
  click: NonNullable<PlanFields['day_ends']>,
): TripItinerary {
  const { date, ...ends } = click;
  const before = itinerary.day_ends?.[date] ?? { start: 'open', end: 'open' };
  return { ...itinerary, day_ends: { ...itinerary.day_ends, [date]: { ...before, ...ends } } };
}
