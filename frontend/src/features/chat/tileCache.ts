/**
 * Browser-side cache for OpenStreetMap raster tiles.
 *
 * The map is interactive and the same tiles are requested again and again when
 * the user hovers between stops or zooms back into a place. Leaflet normally
 * relies on the browser HTTP cache; this module keeps a bounded, inspectable
 * Cache Storage instead so we can pre-cache the trip and stay under a known
 * byte limit.
 *
 * The limit is deliberately below the requested maximum: ten itinerary places
 * at zoom 10–16 in a 5×5 tile block per place need roughly 1,750 tiles. At an
 * observed/assumed 20–40 KiB per OSM tile that is about 35–70 MiB. A 128 MiB
 * cap leaves room for on-demand panning and zooming without reaching 250 MiB.
 */

export const TILE_CACHE_NAME = 'traveller-map-tiles-v1';
export const TILE_CACHE_LIMIT_BYTES = 128 * 1024 * 1024;
export const PRECACHE_ZOOMS = [10, 11, 12, 13, 14, 15, 16] as const;
/** 2 = a 5×5 block around each place. */
export const PRECACHE_RADIUS = 2;
/** Used only for estimates when a stored tile has no size recorded. */
const FALLBACK_TILE_BYTES = 20 * 1024;
const INDEX_KEY = 'traveller.mapTiles.index.v1';
const PERSIST_DELAY_MS = 300;
const PRECACHE_CONCURRENCY = 4;

export type TilePoint = { lat: number; lng: number };
type TileEntry = { size: number; at: number };
type TileIndex = Record<string, TileEntry>;

let index: TileIndex | null = null;
let persistTimer: ReturnType<typeof setTimeout> | null = null;

function readIndex(): TileIndex {
  try {
    const stored: unknown = JSON.parse(localStorage.getItem(INDEX_KEY) ?? '{}');
    return typeof stored === 'object' && stored !== null
      ? (stored as TileIndex)
      : {};
  } catch {
    return {};
  }
}

function currentIndex(): TileIndex {
  if (index === null) index = readIndex();
  return index;
}

function persistNow() {
  if (persistTimer !== null) {
    clearTimeout(persistTimer);
    persistTimer = null;
  }
  try {
    localStorage.setItem(INDEX_KEY, JSON.stringify(currentIndex()));
  } catch {
    // The cache still works for this visit when storage is disabled.
  }
}

function schedulePersist() {
  if (persistTimer !== null) return;
  persistTimer = setTimeout(() => {
    persistTimer = null;
    persistNow();
  }, PERSIST_DELAY_MS);
}

function record(url: string, size: number) {
  currentIndex()[url] = { size, at: Date.now() };
  schedulePersist();
}

function touch(url: string) {
  const entry = currentIndex()[url];
  if (entry) {
    entry.at = Date.now();
    schedulePersist();
  }
}

function sizeOf(entry: TileEntry): number {
  return Number.isFinite(entry.size) && entry.size > 0
    ? entry.size
    : FALLBACK_TILE_BYTES;
}

/** The URL used by both Leaflet and the pre-cache. */
export function tileUrl(zoom: number, x: number, y: number): string {
  return `https://tile.openstreetmap.org/${zoom}/${x}/${y}.png`;
}

export function tileCoordinates(
  point: TilePoint,
  zoom: number,
): { x: number; y: number } {
  const scale = 2 ** zoom;
  const x = Math.floor(((point.lng + 180) / 360) * scale);
  const lat = (point.lat * Math.PI) / 180;
  const y = Math.floor(
    ((1 - Math.log(Math.tan(lat) + 1 / Math.cos(lat)) / Math.PI) / 2) * scale,
  );
  return {
    x: ((x % scale) + scale) % scale,
    y: Math.min(scale - 1, Math.max(0, y)),
  };
}

/** A square block of tiles around one place. */
export function tileUrlsForPoint(
  point: TilePoint,
  zoom: number,
  radius = PRECACHE_RADIUS,
): string[] {
  const { x, y } = tileCoordinates(point, zoom);
  const scale = 2 ** zoom;
  const urls: string[] = [];
  for (let dx = -radius; dx <= radius; dx += 1) {
    for (let dy = -radius; dy <= radius; dy += 1) {
      const tx = ((x + dx) % scale + scale) % scale;
      const ty = Math.min(scale - 1, Math.max(0, y + dy));
      urls.push(tileUrl(zoom, tx, ty));
    }
  }
  return urls;
}

/** Every tile URL for the given places, de-duplicated across nearby stops. */
export function tileUrlsForPoints(
  points: TilePoint[],
  zooms: readonly number[] = PRECACHE_ZOOMS,
  radius = PRECACHE_RADIUS,
): string[] {
  const seen = new Set<string>();
  for (const point of points) {
    for (const zoom of zooms) {
      for (const url of tileUrlsForPoint(point, zoom, radius)) seen.add(url);
    }
  }
  return [...seen];
}

export type PrecacheEstimate = {
  tiles: number;
  /** At the observed 20 KiB average. */
  estimatedMiB: number;
};

/** What a pre-cache run would request, before de-duplication. */
export function estimatePrecache(
  points: TilePoint[],
  zooms: readonly number[] = PRECACHE_ZOOMS,
  radius = PRECACHE_RADIUS,
): PrecacheEstimate {
  const unique = tileUrlsForPoints(points, zooms, radius);
  return {
    tiles: unique.length,
    estimatedMiB: (unique.length * FALLBACK_TILE_BYTES) / (1024 * 1024),
  };
}

async function openCache(): Promise<Cache | null> {
  try {
    if (typeof caches === 'undefined') return null;
    return await caches.open(TILE_CACHE_NAME);
  } catch {
    return null;
  }
}

async function prune(cache: Cache): Promise<void> {
  const entries = Object.entries(currentIndex());
  let total = entries.reduce((sum, [, entry]) => sum + sizeOf(entry), 0);
  if (total <= TILE_CACHE_LIMIT_BYTES) return;

  // Oldest first. The pre-cache is smaller than the limit; this only removes
  // tiles the user has not looked at for the longest time.
  entries.sort((a, b) => a[1].at - b[1].at);
  for (const [url, entry] of entries) {
    if (total <= TILE_CACHE_LIMIT_BYTES) break;
    await cache.delete(url);
    delete currentIndex()[url];
    total -= sizeOf(entry);
  }
  persistNow();
}

async function fetchTile(cache: Cache, url: string): Promise<Blob | null> {
  try {
    const response = await fetch(url, {
      mode: 'cors',
      credentials: 'omit',
      cache: 'no-store',
    });
    if (!response.ok) return null;
    const blob = await response.blob();
    if (!blob.size) return null;
    await cache.put(
      url,
      new Response(blob, {
        headers: { 'Content-Type': blob.type || 'image/png' },
      }),
    );
    record(url, blob.size);
    await prune(cache);
    return blob;
  } catch {
    return null;
  }
}

/**
 * Returns a tile blob from Cache Storage, or fetches and stores it. A null
 * result lets the Leaflet layer fall back to the normal `<img>` URL.
 */
export async function loadCachedTile(url: string): Promise<Blob | null> {
  const cache = await openCache();
  if (!cache) return null;
  const hit = await cache.match(url);
  if (hit) {
    touch(url);
    return hit.blob();
  }
  return fetchTile(cache, url);
}

/** Warms the cache around every place, with a small number of parallel requests. */
export async function precacheTiles(
  points: TilePoint[],
): Promise<{ requested: number; failed: number }> {
  const cache = await openCache();
  if (!cache || points.length === 0) return { requested: 0, failed: 0 };
  const urls = tileUrlsForPoints(points);
  let cursor = 0;
  let failed = 0;

  const worker = async () => {
    while (cursor < urls.length) {
      const url = urls[cursor];
      cursor += 1;
      if (await loadCachedTile(url)) continue;
      failed += 1;
    }
  };

  await Promise.all(
    Array.from(
      { length: Math.min(PRECACHE_CONCURRENCY, urls.length) },
      () => worker(),
    ),
  );
  persistNow();
  return { requested: urls.length, failed };
}
