// @vitest-environment jsdom
/// <reference types="vitest/jsdom" />
import { cleanup, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { PlaceSuggestions, TripItinerary } from '../src/api/client';
import { PlaceCards } from '../src/features/chat/PlaceCards';
import { formatDistance, placeFee, placeKind } from '../src/features/chat/placeText';
import { routeFromItinerary, stepIdsOf } from '../src/features/chat/route';
import { plannedItinerary } from '../src/mocks/itinerary';

afterEach(cleanup);

const castle = {
  id: 'osm-W102',
  kind: 'sight' as const,
  name: 'Castelo de São Jorge',
  category: 'attraction',
  coordinates: { latitude: 38.7139, longitude: -9.1335 },
  distance_m: 541,
  description: 'Das Castelo de São Jorge ist eine Festungsanlage.',
  image_url: 'https://upload.wikimedia.org/castelo.jpg',
  wikipedia_url: 'https://de.wikipedia.org/wiki/Castelo',
  website: 'https://www.castelodesaojorge.pt/',
  opening_hours: 'Mo-Su 09:00-21:00',
  fee: true,
  charge: '15 EUR',
};
const restaurant = {
  id: 'osm-N2',
  kind: 'restaurant' as const,
  name: 'la vita e bella',
  category: 'restaurant',
  coordinates: { latitude: 38.711, longitude: -9.138 },
  distance_m: 1200,
  cuisine: ['italian', 'pizza'],
};
const suggestions: PlaceSuggestions = {
  kind: 'sights',
  date: '2027-05-21',
  time: null,
  near: { label: 'Rua Augusta 100', latitude: 38.7101, longitude: -9.1374 },
  places: [castle, restaurant],
};

describe('PlaceCards', () => {
  it('shows what is known about each place and adds one by click', async () => {
    const onAdd = vi.fn();
    render(
      <PlaceCards suggestions={suggestions} addedIds={new Set(['osm-N2'])} disabled={false} onAdd={onAdd} />,
    );
    const [first, second] = screen.getAllByRole('listitem');
    expect(within(first).getByText('Castelo de São Jorge')).toBeTruthy();
    expect(within(first).getByText('Sight · 541 m')).toBeTruthy();
    expect(within(first).getByText('Mo-Su 09:00-21:00 · Entrance 15 EUR')).toBeTruthy();
    expect(within(first).getByText(/Festungsanlage/)).toBeTruthy();
    expect(within(first).getByRole('link', { name: /Website/ }).getAttribute('href')).toBe(castle.website);
    expect(within(first).getByRole('link', { name: /Wikipedia/ })).toBeTruthy();
    expect(first.querySelector('img')?.getAttribute('src')).toBe(castle.image_url);

    // A restaurant has no picture, no text and no article: the card still works.
    expect(within(second).getByText('italian, pizza · 1.2 km')).toBeTruthy();
    expect(second.querySelector('img')).toBeNull();
    expect(within(second).queryByRole('link')).toBeNull();
    // It is in the day already.
    expect(within(second).getByRole<HTMLButtonElement>('button', { name: /In your day/ }).disabled).toBe(true);

    await userEvent.setup().click(within(first).getByRole('button', { name: /Add to day/ }));
    expect(onAdd).toHaveBeenCalledWith(castle);
    expect(screen.getByText(/There are no ratings in this data/)).toBeTruthy();
  });

  it('names kind, distance and entrance fee only as far as they are known', () => {
    expect(formatDistance(450)).toBe('450 m');
    expect(formatDistance(null)).toBeNull();
    expect(placeKind({ kind: 'restaurant', cuisine: [] })).toBe('Restaurant');
    expect(placeKind({ kind: 'sight', category: 'viewpoint' })).toBe('Viewpoint');
    expect(placeFee({ fee: false })).toBe('Free entrance');
    expect(placeFee({ fee: true })).toBe('Entrance fee');
    expect(placeFee({})).toBeNull();
  });
});

describe('day items in the plan', () => {
  const itinerary: TripItinerary = {
    ...plannedItinerary,
    items: [
      { date: '2027-05-20', start: '19:00', end: '20:30', kind: 'restaurant', title: 'la vita e bella', place: restaurant },
      { date: '2027-05-21', start: '10:00', end: '18:00', kind: 'appointment', title: 'Konferenz', place: { name: 'Kongresszentrum' } },
      { date: '2027-05-21', start: null, end: null, kind: 'sight', title: 'Castelo de São Jorge', place: castle },
    ],
  };

  it('puts each entry into its day, in the order of the day', () => {
    const route = routeFromItinerary(itinerary, 'Berlin → Lissabon')!;
    expect(route.days.map((day) => [day.date, day.label, day.locked])).toEqual([
      ['2027-05-20', 'Travel day', false],
      ['2027-05-21', 'Plans', false],
    ]);
    // The dinner comes after the flight of the same day.
    expect(route.days[0].sections.map((section) => section.id)).toEqual(['out', 'item-0']);
    const [appointment, sight] = route.days[1].sections;
    expect(sight.summary).toBe('Sight');
    expect(route.days[0].sections[1].summary).toBe('italian, pizza');
    expect([appointment.kind, appointment.title, appointment.summary]).toEqual(['event', 'Konferenz', 'Kongresszentrum']);
    expect(appointment.badge?.text).toBe('Your appointment');
    // No coordinates: nothing for the map, and nothing breaks.
    expect(appointment.steps).toEqual([]);
    expect(stepIdsOf(route, appointment.id)).toEqual([]);
    // An entry without a time comes last and is marked.
    expect([sight.kind, sight.untimed]).toEqual(['sight', true]);
    // Its pin on the map carries its number in the day.
    expect(sight.steps[0].from.pin).toEqual({ text: '2', color: '#0f8a8a' });
    expect(route.days[0].sections[1].steps[0].from.pin?.text).toBe('2');
    // Entries have no price: the costs are still the flight.
    expect(route.costs?.total).toBe(189);
  });

  it('opens every day of a chosen round trip, also the empty ones', () => {
    const back = {
      ...plannedItinerary.routes[0],
      kind: 'return' as const,
      departure: '2027-05-23T18:00:00+01:00',
      arrival: '2027-05-23T22:45:00+02:00',
      legs: plannedItinerary.routes[0].legs.map((leg) => ({
        ...leg,
        departure: '2027-05-23T18:00:00+01:00',
        arrival: '2027-05-23T22:45:00+02:00',
      })),
    };
    const route = routeFromItinerary({ ...itinerary, routes: [...itinerary.routes, back] })!;
    expect(route.days.map((day) => [day.date.slice(8), day.label, day.locked])).toEqual([
      ['20', 'Outbound', false],
      ['21', 'Plans', false],
      ['22', 'Free', false],
      ['23', 'Return', false],
    ]);
  });
});
