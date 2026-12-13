import { useId } from 'react';
import type { Itinerary, ItineraryDay, ItineraryStep } from './itinerary';
import {
  dayTabLabel,
  formatBudgetChip,
  formatEstimatedTime,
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
  onOpenDetails: () => void;
};

const panelPadding =
  'pl-9 pr-8 max-[1280px]:px-6 max-[700px]:px-4';

const chipBase =
  'inline-flex h-[28px] max-w-full items-center whitespace-nowrap rounded-[18px] border px-3 font-ui text-[10px] font-medium leading-none transition-colors';

const chipButton = `${chipBase} border-[#e3e9e7] bg-white text-[#08252a] hover:border-[#b7d5cb] hover:bg-tint`;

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
        className={`${chipBase} border-[#e3e9e7] bg-mint text-teal`}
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
      className={chipButton}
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
  isActive,
  isSelected,
  onHover,
  onClick,
}: {
  step: ItineraryStep;
  day: ItineraryDay;
  isActive: boolean;
  isSelected: boolean;
  onHover: (id: string | null) => void;
  onClick: (id: string) => void;
}) {
  const reference = step.reference;
  const hasReference = reference !== null;
  // The stop row carries the selection/hover state; the reference card stays
  // a neutral external link.
  const rowTone = isSelected
    ? 'border-[#a7d9d1] bg-tint'
    : isActive
      ? 'border-[#cfe4dc] bg-[#f6fbf9]'
      : 'border-[#e3e9e7] bg-white';

  return (
    <article
      className={`group grid cursor-pointer ${
        hasReference
          ? 'grid-cols-[30px_minmax(0,1fr)_113px]'
          : 'grid-cols-[30px_minmax(0,1fr)_auto]'
      } min-h-[110px] items-start gap-x-[14px] gap-y-2 rounded-[3px] border p-[13px] transition-colors duration-150 max-[700px]:grid-cols-[30px_minmax(0,1fr)] ${rowTone}`}
      data-step-id={step.id}
      onMouseEnter={() => onHover(step.id)}
      onMouseLeave={() => onHover(null)}
      onClick={() => onClick(step.id)}
    >
      <span
        className="grid h-[30px] w-[30px] place-items-center rounded-full bg-mint font-ui text-[10px] font-bold text-teal"
        aria-hidden="true"
      >
        {String(step.index).padStart(2, '0')}
      </span>

      <div className="min-w-0">
        <h3 className="truncate font-serif text-[17px] leading-[1.2] font-normal tracking-normal text-[#08252a]">
          {step.name}
        </h3>
        <p className="mt-1 truncate font-ui text-[10px] leading-[1.2] font-medium text-[#697579]">
          {step.subtitle ?? day.area ?? 'Point of interest'}
        </p>
        {step.tags.length > 0 && (
          <p className="mt-1 truncate font-ui text-[10px] leading-[1.2] text-[#697579]">
            {step.tags.join(' · ')}
          </p>
        )}
      </div>

      <div className="flex min-w-0 flex-col items-end gap-[5px] max-[700px]:col-start-2 max-[700px]:mt-1 max-[700px]:items-start">
        <span
          className="text-right font-ui text-[9px] leading-[1.2] font-medium whitespace-nowrap text-[#08252a]"
          title="Estimated visit time"
        >
          {formatEstimatedTime(step.estimatedMinutes, step.transport)}
        </span>

        {reference && (
          <a
            href={reference.url}
            target="_blank"
            rel="noreferrer"
            className="flex w-full flex-col gap-[5px] rounded-[10px] border border-[#e3e9e7] bg-white px-[10px] py-[10px] text-left transition-colors hover:border-[#cfe4dc] hover:bg-[#f6fbf9]"
            onClick={(event) => event.stopPropagation()}
            aria-label={`Open the website for ${step.name} in a new tab`}
            title={reference.url}
          >
            <span className="truncate font-ui text-[9px] font-semibold leading-[1.2] text-teal uppercase">
              {reference.label}
            </span>
            <span className="truncate font-ui text-[10px] font-medium leading-[1.2] text-[#08252a]">
              {reference.meta}
            </span>
            <span className="truncate font-ui text-[9px] font-normal leading-[1.2] text-[#697579]">
              {reference.linkLabel}
            </span>
          </a>
        )}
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
  const arrowId = `timeline-arrow-${useId().replace(/[^a-zA-Z0-9_-]/g, '')}`;

  return (
    <footer className={`shrink-0 pt-3 pb-6 ${panelPadding}`}>
      <div className="overflow-x-auto pb-2 [scrollbar-color:#b7cec6_transparent] [scrollbar-width:thin] [&::-webkit-scrollbar]:h-1.5 [&::-webkit-scrollbar-thumb]:rounded-full [&::-webkit-scrollbar-thumb]:bg-[#b7cec6] [&::-webkit-scrollbar-track]:rounded-full [&::-webkit-scrollbar-track]:bg-[#edf3f0]">
        <div className="relative flex w-max min-w-full items-center gap-[10px] p-[5px]">
          {/*
            The grey line and its arrowhead are one SVG. The line ends at the
            marker, so no separate line continues past the arrow tip.
          */}
          <svg
            className="pointer-events-none absolute top-1/2 left-0 h-[18px] -translate-y-1/2 overflow-visible"
            style={{ width: 'calc(100% - 10px)' }}
            aria-hidden="true"
          >
            <defs>
              <marker
                id={arrowId}
                viewBox="0 0 10 10"
                refX="9"
                refY="5"
                markerWidth="10"
                markerHeight="10"
                markerUnits="userSpaceOnUse"
                orient="auto"
              >
                <path
                  d="M0 0 L10 5 L0 10"
                  fill="none"
                  stroke="#bcbcbc"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              </marker>
            </defs>
            <line
              x1="0"
              y1="9"
              x2="100%"
              y2="9"
              stroke="#bcbcbc"
              strokeWidth="2"
              strokeLinecap="round"
              markerEnd={`url(#${arrowId})`}
            />
          </svg>

          {days.map((day, index) => {
            const selected = day.dayNumber === selectedDayNumber;
            const label = departure
              ? dayTabLabel(departure, index)
              : `Day ${day.dayNumber}`;
            return (
              <button
                key={day.dayNumber}
                type="button"
                className={`relative z-10 flex h-[78px] w-[77px] shrink-0 flex-col items-start justify-start gap-[3px] rounded-[13px] p-2.5 text-left transition-colors ${
                  selected
                    ? 'bg-[#b2ebdf]'
                    : 'bg-mint hover:bg-[#cff0e8]'
                }`}
                aria-pressed={selected}
                aria-label={`Day ${day.dayNumber}: ${day.tagline}`}
                onClick={() => onSelect(day.dayNumber)}
              >
                <span className="font-ui text-[16px] leading-[1.2] font-bold whitespace-nowrap text-black">
                  {label}
                </span>
                <span className="w-full truncate font-ui text-[13px] leading-[1.2] font-light text-[#8f9190]">
                  {day.tagline}
                </span>
                <span className="font-ui text-[13px] leading-[1.2] font-semibold text-[#119761]">
                  {formatEuro(day.estimatedCost)}
                </span>
              </button>
            );
          })}
        </div>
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
  onOpenDetails,
}: Props) {
  const selectedDay =
    itinerary.days.find((day) => day.dayNumber === selectedDayNumber) ??
    itinerary.days[0] ??
    null;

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

      <header
        className={`shrink-0 pt-[34px] pb-4 max-[700px]:pt-5 ${panelPadding}`}
      >
        <p className="truncate font-ui text-[10px] font-semibold tracking-[1.5px] text-teal uppercase">
          {tripHeadline}
        </p>
        <div className="mt-4 flex flex-wrap items-center gap-2">
          <button
            type="button"
            className={chipButton}
            aria-label="Dates & travelers"
            onClick={onOpenDetails}
          >
            {datesLabel ?? 'Dates'}
          </button>
          <button
            type="button"
            className={chipButton}
            aria-label="Travelers and trip details"
            onClick={onOpenDetails}
          >
            {formatTravellers(travellers) ?? 'Travelers'}
          </button>
          <button
            type="button"
            className={chipButton}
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
          <div className={`shrink-0 pb-4 ${panelPadding}`}>
            <h3 className="font-ui text-[36px] leading-[1.2] font-extrabold tracking-normal text-[#08252a]">
              Day {selectedDay.dayNumber}
            </h3>
          </div>

          <div
            className={`min-h-0 flex-1 overflow-y-auto pb-5 [scrollbar-gutter:stable] max-[1000px]:overflow-visible ${panelPadding}`}
          >
            <div className="flex flex-col gap-4">
              {selectedDay.steps.map((step) => (
                <StopCard
                  key={step.id}
                  step={step}
                  day={selectedDay}
                  isActive={step.id === activeStepId}
                  isSelected={step.id === selectedStepId}
                  onHover={onStepHover}
                  onClick={onStepClick}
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
            <p className="font-ui text-[10px] font-semibold tracking-[1.5px] text-teal uppercase">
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
