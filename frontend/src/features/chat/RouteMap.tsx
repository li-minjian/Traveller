import * as L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import { Maximize2, Minimize2 } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { greatCircle } from './route';
import type { RoutePoint, RouteStep } from './route';
import { loadCachedTile, precacheTiles } from './tileCache';

type Props = {
  /** The steps of the chosen day; empty before any search. */
  steps: RouteStep[];
  /** The steps the map zooms to; empty for the whole day. */
  activeIds: string[];
  /** What the map shows, e.g. "Day 1 · Flight to Munich Airport". */
  label: string | null;
  onStepClick: (stepId: string) => void;
  /** Shown below the map, e.g. the costs of the trip. */
  footer?: ReactNode;
  /** Places the agent just offered for this day: numbered like the cards in the chat. */
  candidates?: Candidate[];
  /**
   * True if the offered places belong to no day (places to stay): the map then
   * shows only them, instead of the day with them somewhere in it.
   */
  candidatesOnly?: boolean;
  /** The area the offered places were searched in: a circle around a point. */
  area?: SearchArea | null;
};

export type SearchArea = { lat: number; lng: number; radiusKm: number; label: string };
export type Candidate = { id: string; number: number; name: string; lat: number; lng: number };

const TILES = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png';
const ATTRIBUTION =
  '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';
/** The colours of the sections in the plan: flights blue, ways on the ground amber. */
const FLIGHT = '#087e78';
const GROUND = '#087e78';
const PIN_INK = '#00151a';
const PIN_ACTIVE = '#087e78';
const STATIONARY = new Set(['airport', 'change', 'stay', 'place']);

function escapeHtml(text: string): string {
  return text.replace(
    /[&<>"']/g,
    (char) =>
      ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char] ?? char,
  );
}

function pinIcon(text: string, active: boolean, color: string): L.DivIcon {
  const size = active
    ? 'h-9 min-w-9 border-[3px] text-[12px]'
    : 'h-7 min-w-7 border-2 text-[10px]';
  return L.divIcon({
    className: 'map-pin',
    html: `<span class="flex items-center justify-center whitespace-nowrap rounded-full border-white px-1.5 font-bold leading-none text-white shadow-md ${size}" style="background:${active ? PIN_ACTIVE : color}">${escapeHtml(text)}</span>`,
    iconSize: [active ? 44 : 36, active ? 36 : 28],
    iconAnchor: [active ? 22 : 18, active ? 18 : 14],
  });
}

function key(place: RoutePoint): string {
  return `${place.lat.toFixed(4)},${place.lng.toFixed(4)}`;
}

/** The pin of a place: its text and colour, or null for a plain stop on the way. */
function pin(place: RoutePoint): { text: string; color: string } | null {
  if (place.pin) return place.pin;
  if (place.role === 'home') return { text: 'Start', color: PIN_INK };
  if (place.role === 'stay') return { text: 'Stay', color: PIN_INK };
  return place.code ? { text: place.code, color: PIN_INK } : null;
}

function stepLine(step: RouteStep): [number, number][] {
  // The backend's exact path wins for every mode. Flights currently have no
  // shape, so they fall back to the great-circle arc.
  if (step.line && step.line.length > 1) return step.line;
  if (step.kind === 'flight') return greatCircle(step.from, step.to);
  return [
    [step.from.lat, step.from.lng],
    [step.to.lat, step.to.lng],
  ];
}

/**
 * Leaflet tile layer backed by Cache Storage. When a tile is cached it is
 * loaded from a local blob; otherwise it is fetched, stored and then shown.
 * Without Cache Storage (e.g. jsdom) the normal image URL is used.
 */
type TileLayerConstructor = new (
  url: string,
  options?: L.TileLayerOptions,
) => L.TileLayer;

const CachedTileLayer = L.TileLayer.extend({
  createTile(this: L.TileLayer, coords: L.Coords, done: L.DoneCallback) {
    const tile = document.createElement('img');
    tile.alt = '';
    tile.setAttribute('role', 'presentation');
    const url = this.getTileUrl(coords);

    const fallback = () => {
      tile.onload = () => done(undefined, tile);
      tile.onerror = () => done(new Error('Tile failed to load'), tile);
      tile.src = url;
    };

    void loadCachedTile(url)
      .then((blob) => {
        if (!blob) {
          fallback();
          return;
        }
        const objectUrl = URL.createObjectURL(blob);
        tile.onload = () => {
          URL.revokeObjectURL(objectUrl);
          done(undefined, tile);
        };
        tile.onerror = () => {
          URL.revokeObjectURL(objectUrl);
          fallback();
        };
        tile.src = objectUrl;
      })
      .catch(fallback);
    return tile;
  },
}) as unknown as TileLayerConstructor;

/**
 * Right panel: one map with the places and lines of the chosen day. It shows
 * the whole day, or zooms to the active section or leg: far out for a flight,
 * close in for a walk.
 */
export function RouteMap({
  steps,
  activeIds,
  label,
  onStepClick,
  footer,
  candidates = [],
  candidatesOnly = false,
  area = null,
}: Props) {
  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<L.Map | null>(null);
  /** The first view is set without animation; later changes fly there. */
  const placedRef = useRef(false);
  /** What the map currently shows, to show it again after a resize. */
  const boundsRef = useRef<L.LatLngBounds | null>(null);
  const [expanded, setExpanded] = useState(false);
  // Changes whenever the steps do, e.g. when the way to the airport is planned again.
  const stepsKey = steps
    .map((step) => `${step.id}@${step.start}@${step.kind}`)
    .join(',');
  const activeKey = activeIds.join(',');
  const candidatesKey = candidates.map((candidate) => candidate.id).join(',');
  const stepsRef = useRef(steps);
  const activeRef = useRef(activeIds);
  const candidatesRef = useRef(candidates);
  const areaKey = area ? `${area.lat},${area.lng},${area.radiusKm}` : '';
  const areaRef = useRef(area);
  useEffect(() => {
    stepsRef.current = steps;
    activeRef.current = activeIds;
    candidatesRef.current = candidates;
    areaRef.current = area;
  });

  // Warm the tile cache around the places of this day in the background.
  // The tile layer still fetches anything else on demand.
  useEffect(() => {
    const points = [
      ...stepsRef.current.flatMap((step) => [step.from, step.to]),
      ...candidatesRef.current.map((candidate) => ({
        lat: candidate.lat,
        lng: candidate.lng,
      })),
    ];
    const unique = [
      ...new Map(
        points.map((point) => [
          `${point.lat.toFixed(4)},${point.lng.toFixed(4)}`,
          point,
        ]),
      ).values(),
    ];
    if (unique.length === 0) return;
    const timer = setTimeout(() => {
      void precacheTiles(unique);
    }, 1200);
    return () => clearTimeout(timer);
  }, [stepsKey, candidatesKey]);

  // Create the map once; StrictMode mounts effects twice in development.
  useEffect(() => {
    const container = containerRef.current;
    if (!container || mapRef.current) return;
    const map = L.map(container, {
      zoomControl: false,
      scrollWheelZoom: true,
      zoomSnap: 0.25,
      minZoom: 2,
      maxZoom: 19,
    }).setView([50, 10], 4);
    const tiles =
      typeof caches !== 'undefined'
        ? new CachedTileLayer(TILES, { attribution: ATTRIBUTION, maxZoom: 19 })
        : L.tileLayer(TILES, { attribution: ATTRIBUTION, maxZoom: 19 });
    tiles.addTo(map);
    L.control.zoom({ position: 'topright' }).addTo(map);
    mapRef.current = map;

    // When the panel changes its size (the page settles, or the user drags a
    // divider), show the same part of the trip again in the new space.
    const resize =
      typeof ResizeObserver === 'function'
        ? new ResizeObserver(() => {
            map.invalidateSize();
            const bounds = boundsRef.current;
            if (bounds)
              map.fitBounds(bounds, { padding: [56, 56], maxZoom: 16, animate: false });
          })
        : null;
    resize?.observe(container);
    const frame = requestAnimationFrame(() => map.invalidateSize());
    return () => {
      cancelAnimationFrame(frame);
      resize?.disconnect();
      // End a running fly animation first; Leaflet would otherwise finish it
      // on the removed map and throw.
      map.stop();
      // A zoom animation ends in a timer; without this flag it would still
      // run on the removed map. Leaflet has no public way to cancel it.
      (map as unknown as { _animatingZoom: boolean })._animatingZoom = false;
      map.remove();
      mapRef.current = null;
      placedRef.current = false;
    };
  }, []);

  // Draw lines and pins, and move the view to the active steps or the whole day.
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    const current = stepsRef.current;
    const activeSet = new Set(activeRef.current);
    const anyActive = current.some((step) => activeSet.has(step.id));
    const layer = L.layerGroup();
    let revealTimer: ReturnType<typeof setTimeout> | null = null;
    let cancelReveal = () => {};

    /** Add the route only once the camera has reached its final position. */
    const revealAfterMove = () => {
      let done = false;
      const show = () => {
        if (done) return;
        done = true;
        map.off('moveend', show);
        map.off('zoomend', show);
        if (revealTimer !== null) clearTimeout(revealTimer);
        revealTimer = null;
        layer.addTo(map);
      };
      map.on('moveend', show);
      map.on('zoomend', show);
      // A click on an already visible step may not move the map at all.
      revealTimer = setTimeout(show, 1000);
      cancelReveal = () => {
        done = true;
        map.off('moveend', show);
        map.off('zoomend', show);
        if (revealTimer !== null) clearTimeout(revealTimer);
        revealTimer = null;
      };
    };

    for (const step of current) {
      if (STATIONARY.has(step.kind)) continue;
      const isActive = activeSet.has(step.id);
      const flight = step.kind === 'flight';
      L.polyline(stepLine(step), {
        color: flight ? FLIGHT : GROUND,
        weight: isActive ? 3.5 : 2.5,
        opacity: anyActive && !isActive ? 0.35 : 0.95,
        // Flights: the direct path. Walks and estimates: not an exact line either.
        dashArray: flight ? '2 10' : step.kind === 'walk' || step.estimated ? '1 8' : undefined,
        lineCap: 'round',
      })
        .on('click', () => onStepClick(step.id))
        .addTo(layer);
    }

    const places = new Map<string, { place: RoutePoint; stepId: string }>();
    for (const step of current) {
      for (const place of [step.from, step.to]) {
        const known = places.get(key(place));
        // The user's own places and airports win over a plain stop at the same spot.
        if (!known || (!pin(known.place) && pin(place)))
          places.set(key(place), { place, stepId: step.id });
      }
    }
    const activeKeys = new Set(
      current
        .filter((step) => activeSet.has(step.id))
        .flatMap((step) => [key(step.from), key(step.to)]),
    );
    for (const [placeKey, { place, stepId }] of places) {
      const isActive = activeKeys.has(placeKey);
      const look = pin(place);
      if (look === null) {
        // A stop on the way: a small dot instead of a pin.
        L.circleMarker([place.lat, place.lng], {
          radius: isActive ? 6 : 4,
          color: '#ffffff',
          weight: 2,
          fillColor: GROUND,
          fillOpacity: 1,
        })
          .bindTooltip(place.name, { className: 'map-tooltip', direction: 'top', offset: [0, -6] })
          .on('click', () => onStepClick(stepId))
          .addTo(layer);
        continue;
      }
      L.marker([place.lat, place.lng], {
        icon: pinIcon(look.text, isActive, look.color),
        title: place.name,
        keyboard: true,
        zIndexOffset: isActive ? 1000 : 0,
      })
        .bindTooltip(place.name, { className: 'map-tooltip', direction: 'top', offset: [0, -14] })
        .on('click', () => onStepClick(stepId))
        .addTo(layer);
    }

    // Where the offered places were searched: a circle, so "near the airport" can be seen.
    const searched = areaRef.current;
    const circle = searched
      ? L.circle([searched.lat, searched.lng], {
          radius: searched.radiusKm * 1000,
          color: '#0d3b2c',
          weight: 1.5,
          opacity: 0.7,
          dashArray: '4 6',
          fillColor: '#0d3b2c',
          fillOpacity: 0.05,
          interactive: false,
        }).addTo(layer)
      : null;
    if (searched)
      L.circleMarker([searched.lat, searched.lng], {
        radius: 4,
        color: '#ffffff',
        weight: 2,
        fillColor: '#0d3b2c',
        fillOpacity: 1,
      })
        .bindTooltip(`Searched around ${searched.label} (${searched.radiusKm} km)`, {
          className: 'map-tooltip', direction: 'top', offset: [0, -6],
        })
        .addTo(layer);

    // Offered places: white pins with the number of their card in the chat.
    const offered = candidatesRef.current;
    for (const candidate of offered) {
      L.marker([candidate.lat, candidate.lng], {
        icon: L.divIcon({
          className: 'map-pin',
          html: `<span class="flex h-6 min-w-6 items-center justify-center rounded-full border-2 border-[#0d3b2c] bg-white px-1 text-[10px] font-bold leading-none text-[#0d3b2c] shadow-md">${candidate.number}</span>`,
          iconSize: [28, 24],
          iconAnchor: [14, 12],
        }),
        title: candidate.name,
        zIndexOffset: 500,
      })
        .bindTooltip(`${candidate.number}. ${candidate.name}`, {
          className: 'map-tooltip', direction: 'top', offset: [0, -12],
        })
        .addTo(layer);
    }

    const shown = anyActive ? current.filter((step) => activeSet.has(step.id)) : current;
    const around = offered.map((candidate): [number, number] => [candidate.lat, candidate.lng]);
    // A fresh list of places is what the user looks at: show it, with the day
    // around it. Places to stay belong to no day: the map shows only them.
    const zoomToOffered = candidatesOnly && !anyActive && around.length > 0;
    const points = zoomToOffered ? around : shown.flatMap((step) => stepLine(step));
    if (!anyActive && !zoomToOffered) points.push(...around);
    if (points.length > 0) {
      const bounds = L.latLngBounds(points);
      // A list on its own is shown with the area that was searched, unless the
      // places lie so close together that their pins would end up on one spot.
      if (zoomToOffered && circle && searched) {
        const centre = L.latLng(searched.lat, searched.lng);
        const farthest = Math.max(...around.map((point) => centre.distanceTo(point)));
        if (searched.radiusKm * 1000 <= farthest * 2.5) bounds.extend(circle.getBounds());
      }
      const single = bounds.getNorthEast().equals(bounds.getSouthWest());
      const animate = placedRef.current;
      placedRef.current = true;
      boundsRef.current = single ? null : bounds;
      // A walk of 200 m needs a closer view than a ride across the city.
      if (single) {
        if (animate) revealAfterMove();
        map.setView(bounds.getCenter(), 14, { animate, duration: 0.6 });
        if (!animate) layer.addTo(map);
      } else if (animate) {
        revealAfterMove();
        map.flyToBounds(bounds, {
          padding: [56, 56],
          maxZoom: 16,
          duration: 0.6,
        });
      } else {
        map.fitBounds(bounds, { padding: [56, 56], maxZoom: 16, animate: false });
        layer.addTo(map);
      }
    } else {
      layer.addTo(map);
      if (placedRef.current) {
        // A new chat: nothing to show any more, back to the wide view.
        placedRef.current = false;
        boundsRef.current = null;
        map.setView([50, 10], 4, { animate: false });
      }
    }
    return () => {
      cancelReveal();
      layer.remove();
    };
  }, [stepsKey, activeKey, candidatesKey, candidatesOnly, areaKey, onStepClick]);

  useEffect(() => {
    if (!expanded) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setExpanded(false);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [expanded]);

  return (
    <aside
      className={`flex min-h-0 min-w-0 flex-col overflow-hidden bg-mist pt-[34px] pr-[26px] pb-6 pl-6 max-[1000px]:h-auto max-[1000px]:min-h-[460px] ${
        expanded ? 'fixed inset-0 z-[60] h-dvh' : 'h-full'
      }`}
    >
      <div className="flex shrink-0 items-center justify-between gap-3 pb-4">
        <p className="truncate font-ui text-[10px] font-semibold tracking-[1.4px] text-teal uppercase">
          Route overview
        </p>
      </div>
      <div className="relative min-h-[280px] flex-1 overflow-hidden rounded-lg bg-map max-[1000px]:h-[60dvh] max-[1000px]:flex-none">
        <div
          // `isolate`: Leaflet's own layers must not cover the label and the button.
          className="map-soft-tiles absolute inset-0 isolate z-0 h-full w-full bg-map"
          ref={containerRef}
          role="region"
          aria-label="Trip route map"
        />
        <div className="pointer-events-none absolute top-3.5 left-3.5 z-30 flex max-w-[calc(100%-72px)] items-center gap-2">
          <button
            type="button"
            className="pointer-events-auto grid h-[38px] w-[38px] shrink-0 place-items-center rounded-lg bg-white text-forest-deep shadow-md hover:bg-[#f5f7f3]"
            onClick={() => setExpanded((value) => !value)}
            aria-label={expanded ? 'Exit full-screen map' : 'Expand map'}
            title={expanded ? 'Exit full-screen map' : 'Expand map'}
          >
            {expanded ? <Minimize2 size={17} /> : <Maximize2 size={17} />}
          </button>
          {label && (
            <p className="m-0 truncate rounded-lg bg-white px-3 py-2 text-[0.78rem] font-semibold text-forest-deep shadow-md">
              {label}
            </p>
          )}
        </div>
        {steps.length > 0 && (
          <p className="pointer-events-none absolute bottom-6 left-3.5 z-30 m-0 rounded-md bg-white/90 px-2 py-1 text-[0.68rem] text-muted shadow-sm">
            Dotted lines are flights, walks and estimates: the direct path, not the exact route.
          </p>
        )}
      </div>
      {!expanded && footer}
    </aside>
  );
}
