import { describe, expect, it } from 'vitest';
import {
  PRECACHE_RADIUS,
  PRECACHE_ZOOMS,
  estimatePrecache,
  tileCoordinates,
  tileUrlsForPoint,
  tileUrlsForPoints,
} from '../src/features/chat/tileCache';

describe('map tile cache', () => {
  it('resolves WGS84 points to slippy-map tiles', () => {
    expect(tileCoordinates({ lat: 0, lng: 0 }, 1)).toEqual({ x: 1, y: 1 });
  });

  it('creates a fixed block of tiles around a place', () => {
    expect(tileUrlsForPoint({ lat: 52.52, lng: 13.4 }, 10, 0)).toHaveLength(1);
    expect(tileUrlsForPoint({ lat: 52.52, lng: 13.4 }, 10, 1)).toHaveLength(9);
  });

  it('de-duplicates tiles shared by nearby places', () => {
    const urls = tileUrlsForPoints(
      [
        { lat: 52.52, lng: 13.4 },
        { lat: 52.5201, lng: 13.4001 },
      ],
      [10],
      PRECACHE_RADIUS,
    );
    expect(new Set(urls).size).toBe(urls.length);
    expect(urls.length).toBeLessThanOrEqual(25 * 2);
  });

  it('estimates the pre-cache for ten places well below the cache limit', () => {
    const places = Array.from({ length: 10 }, (_, index) => ({
      lat: 40 + index,
      lng: 5 + index,
    }));
    const estimate = estimatePrecache(places);
    expect(PRECACHE_ZOOMS).toHaveLength(7);
    // Neighbouring 5×5 blocks overlap, so the de-duplicated count is slightly
    // below 10 places × 7 zooms × 25 tiles (1,750).
    expect(estimate.tiles).toBeGreaterThan(1_700);
    expect(estimate.tiles).toBeLessThanOrEqual(
      10 * 7 * (PRECACHE_RADIUS * 2 + 1) ** 2,
    );
    expect(estimate.estimatedMiB).toBeGreaterThan(20);
    expect(estimate.estimatedMiB).toBeLessThan(50);
  });
});
