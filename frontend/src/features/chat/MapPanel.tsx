import * as L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import { Bookmark, Check, Maximize2, Minimize2 } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import type { Itinerary, ItineraryStep } from './itinerary';
import { mappableSteps, totalCost } from './itinerary';
import { formatEuro, formatEuroWhole } from './format';

type Props = {
  itinerary: Itinerary;
  selectedDayNumber: number;
  /** Selected step; the map flies to it when it changes. */
  selectedStepId: string | null;
  /** Hovered step, previewed as a lighter mint marker. */
  hoveredStepId: string | null;
  /** Budget in EUR from the trip state, or the itinerary's demo budget. */
  budget: number;
  saved: boolean;
  onSaveTrip: () => void;
  onContinue: () => void;
  onStepHover: (stepId: string | null) => void;
  onStepClick: (stepId: string) => void;
};

type LocatedStep = ItineraryStep & { lat: number; lng: number };

const TILES = 'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png';
const ATTRIBUTION =
  '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';

const pinBase =
  'flex items-center justify-center rounded-full border-white font-bold leading-none shadow-md transition-all duration-150 hover:scale-110';
const pinSelected = `${pinBase} h-[42px] w-[42px] border-[3px] bg-teal text-[13px] text-white`;
const pinHovered = `${pinBase} h-[38px] w-[38px] border-2 border-white bg-mint text-[11px] text-teal`;
const pinNormal = `${pinBase} h-[34px] w-[34px] border-2 bg-ink text-[11px] text-white`;
const pinFaded = `${pinBase} h-[28px] w-[28px] border-2 bg-ink text-[9px] text-white opacity-45`;

/** A numbered, circular map pin. Leaflet keeps it anchored to lat/lng. */
function pinIcon(
  index: number,
  {
    selected,
    hovered,
    faded,
  }: { selected: boolean; hovered: boolean; faded: boolean },
): L.DivIcon {
  const size = selected ? 42 : hovered ? 38 : faded ? 28 : 34;
  const style = selected
    ? pinSelected
    : hovered
      ? pinHovered
      : faded
        ? pinFaded
        : pinNormal;
  return L.divIcon({
    className: 'map-pin',
    html: `<span class="${style}">${index}</span>`,
    iconSize: [size, size],
    iconAnchor: [size / 2, size / 2],
    popupAnchor: [0, -size / 2],
  });
}

function budgetSegments(costs: Itinerary['costs'], budget: number) {
  const total = totalCost(costs);
  const denominator = Math.max(budget, total, 1);
  return [
    {
      key: 'flights',
      label: 'Flüge',
      color: '#7890b0',
      amount: costs.flights,
      width: (costs.flights / denominator) * 100,
    },
    {
      key: 'transport',
      label: 'Wege',
      color: '#e8e830',
      amount: costs.transport,
      width: (costs.transport / denominator) * 100,
    },
    {
      key: 'stay',
      label: 'Unterkunft',
      color: '#489858',
      amount: costs.stay,
      width: (costs.stay / denominator) * 100,
    },
  ];
}

function CostOverview({
  itinerary,
  budget,
  onContinue,
}: {
  itinerary: Itinerary;
  budget: number;
  onContinue: () => void;
}) {
  const total = totalCost(itinerary.costs);
  const segments = budgetSegments(itinerary.costs, budget);
  const free = budget - total;
  const usedPercent = budget > 0 ? Math.round((total / budget) * 100) : 0;
  const status =
    free >= 0
      ? `${usedPercent}% des Budgets verplant · ${formatEuro(free)} frei`
      : `${usedPercent}% des Budgets verplant · ${formatEuro(-free)} über Budget`;

  return (
    <section
      className="mt-[15px] shrink-0 rounded-[9px] border border-[#e3e9e7] bg-white px-[11px] pt-[11px] pb-[10px]"
      aria-label="Cost overview"
    >
      <div className="flex items-baseline justify-between gap-3">
        <h2 className="font-ui text-[12px] font-semibold text-[#08252a]">
          Kosten
        </h2>
        <p className="font-ui text-[9px] font-medium text-[#697579]">
          Budget {formatEuroWhole(budget)}
        </p>
      </div>

      <div
        className="mt-2.5 flex h-2.5 overflow-hidden rounded-full bg-[#e8e8e8]"
        role="img"
        aria-label={`${usedPercent} percent of the budget is used`}
      >
        {segments.map((segment) => (
          <span
            key={segment.key}
            className="h-full"
            style={{ width: `${segment.width}%`, backgroundColor: segment.color }}
          />
        ))}
      </div>
      <p className="mt-1.5 font-mono text-[9px] text-[#93a39e]">{status}</p>

      <ul className="mt-1.5 divide-y divide-[#f0f3f1]">
        {segments.map((segment) => (
          <li
            key={segment.key}
            className="flex items-center gap-2 py-[5px] text-[10.5px]"
          >
            <span
              className="h-2.5 w-2.5 shrink-0 rounded-full"
              style={{ backgroundColor: segment.color }}
              aria-hidden="true"
            />
            <span className="min-w-0 flex-1 truncate text-[#425852]">
              {segment.label}
            </span>
            <span className="font-mono text-[9.5px] font-semibold text-[#263d37]">
              {formatEuro(segment.amount)}
            </span>
          </li>
        ))}
      </ul>

      <button
        type="button"
        className="mt-3 flex h-[30px] w-full items-center justify-between rounded-[7px] bg-teal pr-[15px] pl-2.5 text-white transition duration-150 hover:bg-[#0a938b] active:translate-y-px active:bg-[#066d68] active:shadow-inner focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal"
        onClick={onContinue}
        aria-label={`Gesamt ${formatEuro(total)} – continue to the next step`}
        title="Continue to the next step"
      >
        <span className="font-ui text-[11px] font-semibold">Gesamt</span>
        <span className="font-ui text-[11px] font-semibold">
          {formatEuro(total)}
        </span>
      </button>
    </section>
  );
}

/**
 * Right panel: the route map and the cost overview.
 *
 * All located stops stay on the map so the whole route is visible. Stops of the
 * selected day are fully opaque, other days are faded. The active pin is teal
 * and larger, and the map refits when the day changes or flies to a stop that
 * was selected in the itinerary list.
 */
export function MapPanel({
  itinerary,
  selectedDayNumber,
  selectedStepId,
  hoveredStepId,
  budget,
  saved,
  onSaveTrip,
  onContinue,
  onStepHover,
  onStepClick,
}: Props) {
  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<L.Map | null>(null);
  const markersRef = useRef<Record<string, L.Marker>>({});
  const [expanded, setExpanded] = useState(false);
  const steps = mappableSteps(itinerary);

  // Keep the newest itinerary available to the marker effects without making
  // the map re-fit on every selection change.
  const stepsRef = useRef<LocatedStep[]>(steps);
  useEffect(() => {
    stepsRef.current = steps;
  }, [steps]);
  const daysRef = useRef(itinerary.days);
  useEffect(() => {
    daysRef.current = itinerary.days;
  }, [itinerary.days]);
  const stepKey = steps
    .map((step) => `${step.id}:${step.lat}:${step.lng}`)
    .join('|');
  const selectedDay =
    itinerary.days.find((day) => day.dayNumber === selectedDayNumber) ??
    itinerary.days[0];
  const dayStepKey =
    selectedDay?.steps.map((step) => step.id).join('|') ?? '';

  // Create the map once. React StrictMode mounts effects twice in dev, so the
  // cleanup removes the Leaflet instance before the second mount.
  useEffect(() => {
    const container = containerRef.current;
    if (!container || mapRef.current) return;

    const map = L.map(container, {
      zoomControl: false,
      attributionControl: true,
      scrollWheelZoom: true,
      zoomSnap: 0.25,
      minZoom: 3,
      maxZoom: 19,
    }).setView([41.3874, 2.1686], 13);

    L.tileLayer(TILES, {
      attribution: ATTRIBUTION,
      subdomains: 'abc',
      maxZoom: 19,
    }).addTo(map);
    L.control.zoom({ position: 'topright' }).addTo(map);
    mapRef.current = map;

    // jsdom (tests) has no ResizeObserver; the map still renders there.
    const resize =
      typeof ResizeObserver === 'function'
        ? new ResizeObserver(() => map.invalidateSize())
        : null;
    resize?.observe(container);
    const frame = requestAnimationFrame(() => map.invalidateSize());

    return () => {
      cancelAnimationFrame(frame);
      resize?.disconnect();
      map.remove();
      mapRef.current = null;
    };
  }, []);

  // (Re)build the marker layer whenever the route or selected day changes.
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    const layer = L.layerGroup().addTo(map);
    const markers: Record<string, L.Marker> = {};
    const located = stepsRef.current;
    const dayIds = new Set(
      (daysRef.current.find((day) => day.dayNumber === selectedDayNumber) ??
        daysRef.current[0])?.steps.map((step) => step.id) ?? [],
    );
    const dayLocated = located.filter((step) => dayIds.has(step.id));

    for (const step of located) {
      const inDay = dayIds.has(step.id);
      const marker = L.marker([step.lat, step.lng], {
        icon: pinIcon(step.index, {
          selected: false,
          hovered: false,
          faded: !inDay,
        }),
        keyboard: true,
        title: `${String(step.index).padStart(2, '0')} · ${step.name}`,
        riseOnHover: true,
      }).addTo(layer);

      marker.on('mouseover', () => onStepHover(step.id));
      marker.on('mouseout', () => onStepHover(null));
      marker.on('focus', () => onStepHover(step.id));
      marker.on('blur', () => onStepHover(null));
      marker.on('click', () => {
        onStepClick(step.id);
      });
      markers[step.id] = marker;
    }
    markersRef.current = markers;

    // Dotted route line for the stops of the selected day, in visit order.
    if (dayLocated.length > 1) {
      L.polyline(
        dayLocated.map((step) => [step.lat, step.lng] as [number, number]),
        {
          color: '#087e78',
          weight: 2.5,
          opacity: 0.85,
          dashArray: '2 8',
          lineCap: 'round',
          lineJoin: 'round',
        },
      ).addTo(layer);
    }

    const fitSteps = dayLocated.length > 0 ? dayLocated : located;
    let frame: number | null = null;
    if (fitSteps.length > 0) {
      const bounds = L.latLngBounds(
        fitSteps.map((step) => [step.lat, step.lng] as [number, number]),
      );
      // Wait one frame so the flex layout has settled before fitting; a map
      // measured too early keeps the initial city-wide zoom.
      frame = requestAnimationFrame(() => {
        map.invalidateSize();
        map.fitBounds(bounds, { padding: [48, 48], maxZoom: 15 });
      });
    }

    return () => {
      if (frame !== null) cancelAnimationFrame(frame);
      layer.remove();
      markersRef.current = {};
    };
  }, [stepKey, selectedDayNumber, dayStepKey, onStepHover, onStepClick]);

  // Reflect the active/hovered step on the map without rebuilding markers.
  useEffect(() => {
    const dayIds = new Set(
      (daysRef.current.find((day) => day.dayNumber === selectedDayNumber) ??
        daysRef.current[0])?.steps.map((step) => step.id) ?? [],
    );
    const byId = new Map(stepsRef.current.map((step) => [step.id, step]));
    for (const [id, marker] of Object.entries(markersRef.current)) {
      const step = byId.get(id);
      if (!step) continue;
      const selected = id === selectedStepId;
      const hovered = id === hoveredStepId;
      const faded = !dayIds.has(id);
      marker.setIcon(pinIcon(step.index, { selected, hovered, faded }));
      marker.setZIndexOffset(selected ? 1000 : hovered ? 900 : 0);
    }
  }, [selectedStepId, hoveredStepId, stepKey, selectedDayNumber, dayStepKey]);

  // Fit the day on day changes; fly to a stop only when it was selected inside
  // the same day, so switching days does not fight the bounds animation.
  const lastDay = useRef(selectedDayNumber);
  const lastFocus = useRef<string | null>(selectedStepId);
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    if (lastDay.current !== selectedDayNumber) {
      lastDay.current = selectedDayNumber;
      lastFocus.current = selectedStepId;
      return;
    }
    if (!selectedStepId || selectedStepId === lastFocus.current) return;
    lastFocus.current = selectedStepId;
    const step = stepsRef.current.find((item) => item.id === selectedStepId);
    if (step)
      map.flyTo([step.lat, step.lng], Math.max(map.getZoom(), 15), {
        duration: 0.55,
      });
  }, [selectedStepId, selectedDayNumber]);

  // Close the full-screen map with Escape and let Leaflet recalculate its size.
  useEffect(() => {
    if (!expanded) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setExpanded(false);
    };
    window.addEventListener('keydown', onKey);
    const frame = requestAnimationFrame(() => mapRef.current?.invalidateSize());
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener('keydown', onKey);
    };
  }, [expanded]);

  return (
    <aside
      className={`flex min-h-0 min-w-0 flex-col bg-mist pt-[34px] pr-[26px] pb-6 pl-6 max-[1000px]:h-[70dvh] max-[1000px]:min-h-[440px] ${
        expanded
          ? 'fixed inset-0 z-[80] h-dvh bg-mist max-[1000px]:h-dvh'
          : 'h-full'
      }`}
      aria-label="Route and costs"
    >
      <div className="flex shrink-0 items-center justify-between gap-3 pb-4">
        <p className="truncate font-ui text-[10px] font-semibold tracking-[1.4px] text-teal uppercase">
          Route overview
        </p>
        <button
          type="button"
          className={`inline-flex h-8 items-center gap-1.5 rounded-full border px-3 text-[10.5px] font-semibold whitespace-nowrap transition-colors ${
            saved
              ? 'border-[#bfe3d8] bg-tint text-teal'
              : 'border-line bg-white text-[#425852] hover:border-[#b7d5cb] hover:bg-tint'
          }`}
          onClick={onSaveTrip}
          aria-label={
            saved ? 'Saved to your trip' : 'Save this itinerary to a trip'
          }
        >
          {saved ? <Check size={13} /> : <Bookmark size={13} />}
          <span>{saved ? 'Saved' : 'Save trip'}</span>
        </button>
      </div>

      <div className="relative min-h-0 flex-1 overflow-hidden rounded-lg bg-map">
        <div
          className="map-soft-tiles absolute inset-0 h-full w-full"
          ref={containerRef}
          role="region"
          aria-label="Trip map"
        />
        {steps.length === 0 && (
          <p className="absolute inset-0 grid place-items-center p-6 text-center text-[12px] text-[#6a7872]">
            Locations will appear on the map as the itinerary is built.
          </p>
        )}
        <button
          type="button"
          className="absolute top-3 left-3 z-30 grid h-8 w-8 place-items-center rounded-md bg-white/95 text-[#425852] shadow-sm transition-colors hover:bg-tint"
          onClick={() => setExpanded((value) => !value)}
          aria-label={expanded ? 'Exit full-screen map' : 'Expand map'}
          title={expanded ? 'Exit full-screen map' : 'Expand map'}
        >
          {expanded ? <Minimize2 size={15} /> : <Maximize2 size={15} />}
        </button>
      </div>

      {!expanded && (
        <CostOverview
          itinerary={itinerary}
          budget={budget}
          onContinue={onContinue}
        />
      )}
    </aside>
  );
}
