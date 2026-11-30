import { ArrowRight, Heart } from 'lucide-react';
import type { Itinerary, ItineraryDay, ItineraryStep } from './itinerary';
import {
  dayCardLabel,
  dayTabLabel,
  formatBudgetChip,
  formatEuro,
  formatTravellers,
} from './format';

type Props = {
  itinerary: Itinerary;
  /** Day currently shown in the centre list and focused on the map. */
  selectedDayNumber: number;
  /** Departure date (YYYY-MM-DD) for real weekday labels, if known. */
  departure: string | null;
  /** Planner values, used when they agree with the demo itinerary. */
  origin: string | null;
  destination: string | null;
  datesLabel: string | null;
  travellers: number | null;
  budget: number;
  /** Currently highlighted step (hovered or selected on map / in the list). */
  activeStepId: string | null;
  /** The pinned selection; stays highlighted while another card is hovered. */
  selectedStepId: string | null;
  onDaySelect: (dayNumber: number) => void;
  onStepHover: (stepId: string | null) => void;
  onStepClick: (stepId: string) => void;
  onToggleSaved: (stepId: string) => void;
  onOpenDetails: () => void;
};

/** Formats a number like 27331 → "27,331". */
function formatCount(n: number): string {
  return n.toLocaleString('en-US');
}

const chipBase =
  'inline-flex h-[30px] max-w-full items-center whitespace-nowrap rounded-full border px-3.5 text-[11px] font-semibold leading-none transition-colors';

function PreferenceChip({
  label,
  selected = false,
  onClick,
  title,
}: {
  label: string;
  selected?: boolean;
  onClick?: () => void;
  title?: string;
}) {
  if (selected) {
    return (
      <span
        className={`${chipBase} border-[#bfe3d8] bg-mint text-teal`}
        title={title}
        aria-label={`Selected travel style: ${label}`}
      >
        {label}
      </span>
    );
  }

  return (
    <button
      type="button"
      className={`${chipBase} border-line bg-white text-[#263d37] shadow-[0_1px_1px_rgb(0_21_26/0.02)] hover:border-[#b7d5cb] hover:bg-tint`}
      onClick={onClick}
      title={title}
    >
      {label}
    </button>
  );
}

function StopCard({
  step,
  day,
  dateLabel,
  isActive,
  isSelected,
  onHover,
  onClick,
  onToggleSaved,
}: {
  step: ItineraryStep;
  day: ItineraryDay;
  dateLabel: string | null;
  isActive: boolean;
  isSelected: boolean;
  onHover: (id: string | null) => void;
  onClick: (id: string) => void;
  onToggleSaved: (id: string) => void;
}) {
  return (
    <article
      className={`group grid cursor-pointer grid-cols-[30px_minmax(0,1fr)_minmax(136px,172px)] items-start gap-x-4 gap-y-2 rounded-md border px-4 py-3.5 transition-colors duration-150 max-[700px]:grid-cols-[30px_minmax(0,1fr)] ${
        isSelected
          ? 'border-[#bfe3d8] bg-tint'
          : isActive
            ? 'border-[#cfe4dc] bg-[#f6fbf9]'
            : 'border-[#e7ede9] bg-white hover:border-[#cfe4dc] hover:bg-[#fcfefd]'
      }`}
      data-step-id={step.id}
      onMouseEnter={() => onHover(step.id)}
      onMouseLeave={() => onHover(null)}
      onClick={() => onClick(step.id)}
    >
      <span
        className={`mt-0.5 grid h-[30px] w-[30px] place-items-center rounded-full font-mono text-[10px] font-bold transition-colors ${
          isSelected ? 'bg-teal text-white' : 'bg-mint text-teal'
        }`}
        aria-hidden="true"
      >
        {String(step.index).padStart(2, '0')}
      </span>

      <div className="min-w-0">
        <p className="font-mono text-[9.5px] font-bold tracking-[0.1em] text-[#3e928a] uppercase">
          Day {day.dayNumber}
          {dateLabel ? ` · ${dateLabel}` : ''}
        </p>
        <h3 className="mt-1 truncate font-sans text-[1.22rem] leading-snug font-medium tracking-[-0.01em] text-[#0d2923]">
          {step.name}
        </h3>
        <p className="mt-0.5 truncate text-[11.5px] leading-snug text-[#60736d]">
          {step.subtitle ?? day.area ?? 'Point of interest'}
        </p>
        {step.tags.length > 0 && (
          <p className="mt-0.5 truncate text-[11px] leading-snug text-[#84958f]">
            {step.tags.join(' · ')}
          </p>
        )}
      </div>

      <div className="flex min-w-0 flex-col items-end gap-1.5 max-[700px]:col-start-2 max-[700px]:mt-1 max-[700px]:items-start">
        <div className="flex w-full items-center justify-end gap-2 text-[9px] text-[#82938d] max-[700px]:justify-between">
          <span className="font-mono whitespace-nowrap">
            {step.rating !== null ? (
              <>
                ★ {step.rating.toFixed(1)}
                {step.reviewCount !== null && (
                  <span className="text-[#a1aea9]">
                    {' '}
                    ({formatCount(step.reviewCount)})
                  </span>
                )}
              </>
            ) : (
              'ITINERARY'
            )}
          </span>
          <button
            type="button"
            className={`grid h-7 w-7 shrink-0 place-items-center rounded-full transition hover:bg-white ${
              step.saved ? 'text-[#b3261e]' : 'text-[#6b817a] hover:text-teal'
            }`}
            onClick={(event) => {
              event.stopPropagation();
              onToggleSaved(step.id);
            }}
            aria-label={
              step.saved
                ? `Remove ${step.name} from saved`
                : `Save ${step.name}`
            }
            title={step.saved ? 'Remove from saved' : 'Save'}
          >
            <Heart size={14} fill={step.saved ? 'currentColor' : 'none'} />
          </button>
        </div>

        <div className="w-full rounded-md border border-[#e2eae6] bg-white px-2.5 py-2 text-left transition-colors group-hover:border-[#cfe4dc]">
          <p className="truncate font-mono text-[9px] font-bold tracking-[0.06em] text-teal uppercase">
            {step.tags[0] ?? 'Itinerary stop'}
          </p>
          <p className="mt-0.5 truncate text-[10.5px] text-[#465c55]">
            {step.subtitle ?? day.theme ?? 'Point of interest'}
          </p>
          <button
            type="button"
            className="mt-0.5 font-mono text-[9px] font-semibold text-teal underline decoration-[#087e78]/30 underline-offset-2 hover:decoration-teal"
            onClick={(event) => {
              event.stopPropagation();
              onClick(step.id);
            }}
          >
            See on map ↗
          </button>
        </div>
      </div>
    </article>
  );
}

function DayTimeline({
  days,
  selectedDayNumber,
  departure,
  onSelect,
}: {
  days: ItineraryDay[];
  selectedDayNumber: number;
  departure: string | null;
  onSelect: (dayNumber: number) => void;
}) {
  return (
    <footer className="shrink-0 px-8 pt-3 pb-6 max-[1280px]:px-6 max-[700px]:px-4">
      <div className="relative flex items-stretch gap-2 overflow-x-auto pb-1 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
        <span
          className="pointer-events-none absolute inset-x-0 top-1/2 h-px -translate-y-1/2 bg-[#c8d8d1]"
          aria-hidden="true"
        />
        {days.map((day, index) => {
          const selected = day.dayNumber === selectedDayNumber;
          const label = departure
            ? dayTabLabel(departure, index)
            : `Day ${day.dayNumber}`;
          return (
            <button
              key={day.dayNumber}
              type="button"
              className={`relative z-10 flex min-h-[62px] w-[80px] shrink-0 flex-col items-center justify-center rounded-md px-2 py-1.5 text-center transition-colors ${
                selected
                  ? 'bg-[#b2ebdf] ring-1 ring-teal/30'
                  : 'bg-mint hover:bg-[#cff0e8]'
              }`}
              aria-pressed={selected}
              aria-label={`Day ${day.dayNumber}: ${day.tagline}`}
              onClick={() => onSelect(day.dayNumber)}
            >
              <span className="font-mono text-[10.5px] font-bold text-[#12352f]">
                {label}
              </span>
              <span className="mt-0.5 max-w-full truncate text-[9px] text-[#78918b]">
                {day.tagline}
              </span>
              <span className="mt-1 font-mono text-[9.5px] font-bold text-teal">
                {formatEuro(day.estimatedCost)}
              </span>
            </button>
          );
        })}
        <span
          className="relative z-10 ml-auto flex items-center pl-1 text-[#b4c8c1]"
          aria-hidden="true"
        >
          <ArrowRight size={18} strokeWidth={1.5} />
        </span>
      </div>
    </footer>
  );
}

/**
 * Centre panel: trip preferences, the stops of the selected day and the day
 * timeline. Selecting a day swaps the list and refocuses the map; hovering or
 * clicking a stop highlights its marker.
 */
export function ItineraryPanel({
  itinerary,
  selectedDayNumber,
  departure,
  origin,
  destination,
  datesLabel,
  travellers,
  budget,
  activeStepId,
  selectedStepId,
  onDaySelect,
  onStepHover,
  onStepClick,
  onToggleSaved,
  onOpenDetails,
}: Props) {
  const selectedDay =
    itinerary.days.find((day) => day.dayNumber === selectedDayNumber) ??
    itinerary.days[0] ??
    null;
  const selectedIndex = selectedDay
    ? itinerary.days.findIndex((day) => day.dayNumber === selectedDay.dayNumber)
    : 0;
  const dateLabel = selectedDay
    ? dayCardLabel(departure, Math.max(0, selectedIndex))
    : null;

  const tripDestination =
    itinerary.destination || destination || 'Your trip';
  const dayCount = itinerary.days.length;
  const matchesItinerary =
    destination !== null &&
    itinerary.destination.trim() !== '' &&
    destination.trim().toLowerCase() ===
      itinerary.destination.trim().toLowerCase();
  const tripHeadline =
    matchesItinerary && origin
      ? `${origin} ⇄ ${tripDestination} / ${dayCount} DAYS`
      : `${tripDestination} / ${dayCount} DAY${dayCount === 1 ? '' : 'S'}`;

  return (
    <section
      className="flex h-full min-h-0 min-w-0 flex-col overflow-hidden border-r border-line bg-canvas max-[1000px]:h-auto max-[1000px]:min-h-[70dvh] max-[1000px]:border-b max-[1000px]:border-r-0"
      aria-label="Itinerary"
    >
      <h2 className="sr-only">Results for “{itinerary.title}”</h2>

      <header className="shrink-0 px-8 pt-7 pb-5 max-[1280px]:px-6 max-[700px]:px-4 max-[700px]:pt-5">
        <p className="truncate font-mono text-[10px] font-bold tracking-[0.16em] text-[#4f9a93] uppercase">
          {tripHeadline}
        </p>
        <div className="mt-4 flex flex-wrap items-center gap-2">
          <button
            type="button"
            className={`${chipBase} border-line bg-white text-[#263d37] hover:border-[#b7d5cb] hover:bg-tint`}
            aria-label="Dates & travelers"
            onClick={onOpenDetails}
          >
            {datesLabel ?? 'Dates'}
          </button>
          <button
            type="button"
            className={`${chipBase} border-line bg-white text-[#263d37] hover:border-[#b7d5cb] hover:bg-tint`}
            aria-label="Travelers and trip details"
            onClick={onOpenDetails}
          >
            {formatTravellers(travellers) ?? 'Travelers'}
          </button>
          <button
            type="button"
            className={`${chipBase} border-line bg-white text-[#263d37] hover:border-[#b7d5cb] hover:bg-tint`}
            aria-label="Budget and trip details"
            onClick={onOpenDetails}
          >
            {formatBudgetChip(budget)} budget
          </button>
          {itinerary.vibe && (
            <PreferenceChip
              label={itinerary.vibe}
              selected
              title="Selected travel style"
            />
          )}
        </div>
      </header>

      {selectedDay ? (
        <>
          <div className="min-h-0 flex-1 overflow-y-auto px-8 pb-5 [scrollbar-gutter:stable] max-[1280px]:px-6 max-[1000px]:overflow-visible max-[700px]:px-4">
            <div className="flex flex-col gap-3">
              {selectedDay.steps.map((step) => (
                <StopCard
                  key={step.id}
                  step={step}
                  day={selectedDay}
                  dateLabel={dateLabel}
                  isActive={step.id === activeStepId}
                  isSelected={step.id === selectedStepId}
                  onHover={onStepHover}
                  onClick={onStepClick}
                  onToggleSaved={onToggleSaved}
                />
              ))}
            </div>
            {selectedDay.steps.length === 0 && (
              <p className="py-16 text-center text-[13px] text-muted">
                No stops planned for this day yet.
              </p>
            )}
          </div>

          <DayTimeline
            days={itinerary.days}
            selectedDayNumber={selectedDay.dayNumber}
            departure={departure}
            onSelect={onDaySelect}
          />
        </>
      ) : (
        <div className="flex min-h-0 flex-1 items-center justify-center px-8 pb-10">
          <div className="max-w-[340px] text-center text-[#667a73]">
            <p className="font-mono text-[10px] font-bold tracking-[0.16em] text-[#4f9a93] uppercase">
              Itinerary
            </p>
            <h3 className="mt-2 font-display text-[1.8rem] leading-tight text-[#0d2923]">
              Nothing planned yet
            </h3>
            <p className="mt-2 text-[13px] leading-relaxed">
              Start chatting to plan your trip. The itinerary steps will appear
              here as the agent builds your plan.
            </p>
          </div>
        </div>
      )}
    </section>
  );
}
