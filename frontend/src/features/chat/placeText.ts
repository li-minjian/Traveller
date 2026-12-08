import type { PlaceInfo } from '../../api/client';

/** Words for what the Places Service knows about a place; used by the cards and the plan. */

const CATEGORIES: Record<string, string> = {
  attraction: 'Sight',
  museum: 'Museum',
  gallery: 'Gallery',
  viewpoint: 'Viewpoint',
  castle: 'Castle or palace',
  monument: 'Monument',
  restaurant: 'Restaurant',
};
const STAYS: Record<string, string> = {
  hotel: 'Hotel',
  hostel: 'Hostel',
  guest_house: 'Guest house',
  apartment: 'Apartment',
};

type Described = Pick<PlaceInfo, 'kind' | 'category' | 'cuisine' | 'fee' | 'charge' | 'stars'>;

/** "450 m" or "1.2 km". */
export function formatDistance(metres: number | null | undefined): string | null {
  if (metres === null || metres === undefined) return null;
  return metres < 1000 ? `${metres} m` : `${(metres / 1000).toFixed(1)} km`;
}

/** What a place is, in a few words: its kind of food, or its category. */
export function placeKind(place: Partial<Described>): string {
  if (place.kind === 'restaurant')
    return place.cuisine && place.cuisine.length > 0 ? place.cuisine.join(', ') : 'Restaurant';
  if (place.kind === 'accommodation') {
    const what = STAYS[place.category ?? ''] ?? 'Accommodation';
    const stars = placeStars(place.stars);
    return stars ? `${what} · ${stars}` : what;
  }
  return CATEGORIES[place.category ?? ''] ?? 'Sight';
}

/** "4 stars", "3.5 stars", or null if nobody wrote the stars down. */
export function placeStars(stars: number | null | undefined): string | null {
  if (!stars) return null;
  return `${Number.isInteger(stars) ? stars : stars.toFixed(1)} ${stars === 1 ? 'star' : 'stars'}`;
}

/** "Entrance 15 EUR", "Free entrance", "Entrance fee", or null if nobody wrote it down. */
export function placeFee(place: Partial<Described>): string | null {
  if (place.charge) return `Entrance ${place.charge}`;
  if (place.fee === false) return 'Free entrance';
  if (place.fee === true) return 'Entrance fee';
  return null;
}
