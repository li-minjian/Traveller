import type { StoredRoute, TripItinerary } from '../api/client';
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
  airport_buffer_minutes: 120,
  total_price: null,
};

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
    total_price: itinerary.total_price && {
      ...itinerary.total_price,
      unpriced: ['access'],
    },
  };
}
