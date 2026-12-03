// @vitest-environment jsdom
/// <reference types="vitest/jsdom" />
import { cleanup, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { PlaceSuggestions, TripItinerary } from '../src/api/client';
import { PlaceCards } from '../src/features/chat/PlaceCards';
import { formatDistance, placeFee, placeKind, placeStars } from '../src/features/chat/placeText';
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

describe('accommodation', () => {
  const hotel = {
    id: 'osm-N301',
    kind: 'accommodation' as const,
    name: 'Hotel do Chiado',
    category: 'hotel',
    coordinates: { latitude: 38.7108, longitude: -9.1392 },
    distance_m: 210,
    stars: 4,
    address: 'Rua Nova do Almada 114, Lisboa',
    phone: '+351 213 256 100',
    website: 'https://example.org/chiado',
    price_url: 'https://www.booking.com/searchresults.html?ss=Hotel+do+Chiado%2C+Lissabon&checkin=2027-05-20&checkout=2027-05-27',
  };
  const hostel = { id: 'osm-N303', kind: 'accommodation' as const, name: 'Lisbon Lounge Hostel', category: 'hostel' };
  const stays: PlaceSuggestions = {
    kind: 'accommodation',
    category: 'hotel',
    date: null,
    time: null,
    near: { label: 'Lissabon', latitude: 38.7103, longitude: -9.1369 },
    places: [hotel, hostel],
  };

  it('shows stars, address, phone and where to look up prices, but never a price', async () => {
    const onAdd = vi.fn();
    const { container } = render(
      <PlaceCards suggestions={stays} addedIds={new Set()} disabled={false} onAdd={onAdd} />,
    );
    const [first, second] = screen.getAllByRole('listitem');
    expect(within(first).getByText('Hotel · 4 stars · 210 m')).toBeTruthy();
    expect(within(first).getByText('Rua Nova do Almada 114, Lisboa')).toBeTruthy();
    expect(within(first).getByText('+351 213 256 100')).toBeTruthy();
    expect(within(first).getByRole('link', { name: /Website/ }).getAttribute('href')).toBe(hotel.website);
    const prices = within(first).getByRole('link', { name: /Check prices/ });
    expect(prices.getAttribute('href')).toBe(hotel.price_url);
    expect(prices.getAttribute('rel')).toBe('noopener noreferrer');
    // Nothing known about the hostel but its name: no empty lines, no links.
    expect(within(second).getByText('Hostel')).toBeTruthy();
    expect(within(second).queryByRole('link')).toBeNull();
    // The data has no prices: no amount of money anywhere on the cards.
    expect(container.textContent).not.toMatch(/€|EUR|\d+\s?(?:per night|pro Nacht)/);
    expect(screen.getByText(/no prices, no free rooms and no ratings/)).toBeTruthy();

    await userEvent.click(within(second).getByRole('button', { name: 'Stay here' }));
    expect(onAdd).toHaveBeenCalledWith(hostel);
  });

  it('marks the accommodation of the trip', () => {
    render(
      <PlaceCards suggestions={stays} addedIds={new Set(['osm-N301'])} disabled={false} onAdd={vi.fn()} />,
    );
    const chosen = screen.getByRole('button', { name: 'Your accommodation' });
    expect((chosen as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getAllByRole('button', { name: 'Stay here' })).toHaveLength(1);
  });

  it('names the kind and the stars only as far as they are known', () => {
    expect(placeKind({ kind: 'accommodation', category: 'guest_house', stars: 3.5 })).toBe('Guest house · 3.5 stars');
    expect(placeKind({ kind: 'accommodation', category: 'hotel', stars: 1 })).toBe('Hotel · 1 star');
    expect(placeKind({ kind: 'accommodation', category: 'camp_site' })).toBe('Accommodation');
    expect(placeStars(null)).toBeNull();
    expect(placeStars(0)).toBeNull();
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
    // An entry without a time is an open idea of its day, not a part of the timeline.
    const [appointment] = route.days[1].sections;
    const [sight] = route.days[1].ideas;
    expect(route.days[1].sections).toHaveLength(1);
    expect(sight.summary).toBe('Sight');
    expect(route.days[0].sections[1].summary).toBe('italian, pizza');
    expect([appointment.kind, appointment.title, appointment.summary]).toEqual(['event', 'Konferenz', 'Kongresszentrum']);
    expect(appointment.badge?.text).toBe('Your appointment');
    // No coordinates: nothing for the map, and nothing breaks. The entry says why it has no ways.
    expect(appointment.steps).toEqual([]);
    expect(appointment.warning).toMatch(/no way is planned to it/);
    expect(route.days[0].sections[1].warning).toBeUndefined();
    expect(sight.warning).toBeUndefined();
    expect(stepIdsOf(route, appointment.id)).toEqual([]);
    expect([sight.kind, sight.untimed]).toEqual(['sight', true]);
    // Its pin on the map carries a letter in the blue of the ideas; a click still finds it.
    expect(sight.steps[0].from.pin).toEqual({ text: 'A', color: '#1d5fa8' });
    expect(stepIdsOf(route, sight.id)).toEqual([sight.steps[0].id]);
    expect(route.days[1].steps.map((step) => step.id)).toContain(sight.steps[0].id);
    // An entry with a time carries its number in the day.
    expect(route.days[0].sections[1].steps[0].from.pin).toEqual({ text: '2', color: '#0d3b2c' });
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
