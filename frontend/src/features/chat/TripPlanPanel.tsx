import { Clock, Info, Lightbulb, Lock, Shuffle, Trash2, TriangleAlert } from 'lucide-react';
import { useEffect, useId, useRef, useState } from 'react';
import type { PointerEvent as ReactPointerEvent } from 'react';
import type { DayItem } from '../../api/client';
import { formatAmount, localTime } from './format';
import type {
  DayHint,
  HintAction,
  RouteDay,
  RouteSection,
  TripRoute,
} from './route';
import { timelineScrollLeft } from './timelineScroll';

type Props = {
  route: TripRoute | null;
  day: RouteDay | null;
  activeId: string | null;
  busy?: boolean;
  datesLabel: string | null;
  travellersLabel: string | null;
  budgetLabel: string | null;
  /** The plan costs more than the budget: the budget chip is highlighted. */
  overBudget?: boolean;
  onOpenDetails: () => void;
  onSelectDay: (date: string) => void;
  onHover: (id: string | null) => void;
  onSelect: (id: string) => void;
  onAction?: (action: HintAction) => void;
  onSetTime?: (item: DayItem, start: string) => void;
  onRemove?: (item: DayItem) => void;
  changeable?: string[];
  onOtherWays?: (sectionId: string) => void;
  /** A failed search whose result did not replace the plan on screen. */
  issue?: PlanIssue | null;
};

export type PlanIssue = {
  reason: 'budget' | 'max_stops' | 'no_connection' | 'error';
};

const issueCopy: Record<PlanIssue['reason'], { title: string; text: string }> = {
  budget: {
    title: 'No connection within the budget',
    text: 'The plan below is the previous result and does not match the new budget. Raise the budget or adjust the dates to search again.',
  },
  max_stops: {
    title: 'No connection with so few changes',
    text: 'The plan below is the previous result. Allow more changes or adjust the dates to search again.',
  },
  no_connection: {
    title: 'No connection found',
    text: 'The plan below is the previous result. Try other dates or another destination.',
  },
  error: {
    title: 'The search failed',
    text: 'The plan below is the previous result. Please try again.',
  },
};

const panelPadding = 'px-5 max-[1280px]:px-4 max-[700px]:px-4';
const chipBase =
  'inline-flex h-[28px] max-w-full items-center whitespace-nowrap rounded-[18px] border px-3 font-ui text-[10px] font-medium leading-none transition-colors';
const chipButton = `${chipBase} border-[#e3e9e7] bg-white text-[#08252a] hover:border-[#b7d5cb] hover:bg-tint`;
/** The budget chip of the Penpot over-budget variant. */
const chipAlert = `${chipBase} border-[#e3e9e7] bg-[#fbdeca] text-[#08252a] hover:border-[#d9b9a4] hover:bg-[#f9d5bf]`;

function dateParts(date: string) {
  const [year, month, day] = date.split('-').map(Number);
  const utc = new Date(Date.UTC(year, month - 1, day));
  const weekday = new Intl.DateTimeFormat('en-GB', {
    weekday: 'short',
    timeZone: 'UTC',
  }).format(utc);
  return {
    weekday,
    day: date.slice(8, 10),
    short: `${weekday} ${date.slice(8, 10)}.`,
  };
}

/** Penpot-style bottom timeline: fixed-size day tabs and one line/arrow SVG. */
function DayTimeline({
  days,
  selected,
  currency,
  onSelect,
}: {
  days: RouteDay[];
  selected: string | null;
  currency: string;
  onSelect: (date: string) => void;
}) {
  const arrowId = `plan-arrow-${useId().replace(/[^a-zA-Z0-9_-]/g, '')}`;
  const scrollerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const scroller = scrollerRef.current;
    if (!scroller) return;
    // A plain vertical wheel scrolls the timeline sideways, so it never needs
    // Shift. React registers `onWheel` as a passive listener, which makes
    // preventDefault() a no-op, hence the native listener.
    const onWheel = (event: WheelEvent) => {
      const next = timelineScrollLeft({
        deltaX: event.deltaX,
        deltaY: event.deltaY,
        deltaMode: event.deltaMode,
        shiftKey: event.shiftKey,
        ctrlKey: event.ctrlKey,
        scrollLeft: scroller.scrollLeft,
        scrollWidth: scroller.scrollWidth,
        clientWidth: scroller.clientWidth,
      });
      if (next === null) return;
      scroller.scrollLeft = next;
      event.preventDefault();
    };
    scroller.addEventListener('wheel', onWheel, { passive: false });
    return () => scroller.removeEventListener('wheel', onWheel);
  }, []);

  return (
    <footer className={`shrink-0 pt-3 pb-[25px] ${panelPadding}`}>
      <div
        ref={scrollerRef}
        className="overflow-x-auto pb-2 [scrollbar-color:#b7cec6_transparent] [scrollbar-width:thin] [&::-webkit-scrollbar]:h-1.5 [&::-webkit-scrollbar-thumb]:rounded-full [&::-webkit-scrollbar-thumb]:bg-[#b7cec6] [&::-webkit-scrollbar-track]:rounded-full [&::-webkit-scrollbar-track]:bg-[#edf3f0]"
      >
        <div
          className="relative flex w-max min-w-full items-center gap-[10px] p-[5px] pr-10"
          role="tablist"
          aria-label="Days of the trip"
        >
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

          {days.map((day) => {
            const parts = dateParts(day.date);
            const isSelected = day.date === selected;
            return (
              <button
                key={day.date}
                type="button"
                role="tab"
                aria-selected={isSelected}
                disabled={day.locked}
                onClick={() => onSelect(day.date)}
                className={`timeline-day relative z-10 flex h-[78px] w-[77px] shrink-0 flex-col items-start justify-start gap-[3px] rounded-[13px] border-2 p-2.5 text-left transition-colors ${
                  day.locked
                    ? // A day that has nothing planned yet stays the normal tab,
                      // greyed a little instead of faded almost away.
                      'cursor-not-allowed border-dashed border-line bg-mint opacity-100 grayscale-[45%]'
                    : isSelected
                      ? 'border-[#b2ebdf] bg-mint'
                      : 'border-transparent bg-mint hover:bg-[#d4fdf4]'
                }`}
                title={day.locked ? 'Planning single days comes later' : undefined}
              >
                <span className="flex w-full items-center justify-between gap-1 font-ui text-[16px] leading-[1.2] font-bold whitespace-nowrap text-black">
                  {parts.short}
                  {day.locked && <Lock size={11} aria-label="Locked" />}
                </span>
                <span className="w-full truncate font-ui text-[13px] leading-[1.2] font-light text-[#8f9190]">
                  {day.label}
                </span>
                <span className="font-ui text-[13px] leading-[1.2] font-semibold text-[#119761]">
                  {day.cost !== null ? formatAmount(day.cost, currency) : '–'}
                </span>
              </button>
            );
          })}
        </div>
      </div>
    </footer>
  );
}

function SectionRow({
  section,
  number,
  activeId,
  onHover,
  onSelect,
  onOtherWays,
  disabled,
}: {
  section: RouteSection;
  number: number;
  activeId: string | null;
  onHover: (id: string | null) => void;
  onSelect: (id: string) => void;
  onOtherWays?: () => void;
  disabled: boolean;
}) {
  const isActive =
    activeId === section.id ||
    section.steps.some((step) => step.id === activeId);
  const place = section.item?.place;
  const sourceLink = section.links?.[0];
  const website =
    place?.website ?? place?.wikipedia_url ?? sourceLink?.url ?? null;
  const linkLabel = place?.website
    ? 'Website ↗'
    : place?.wikipedia_url
      ? 'Wikipedia ↗'
      : sourceLink?.label
        ? `${sourceLink.label} ↗`
        : null;
  const referenceLabel = place?.name ?? sourceLink?.label ?? null;
  const referenceMeta =
    place?.category ??
    section.badge?.text ??
    section.summary ??
    'Reference';
  const detail =
    section.summary ??
    section.steps[0]?.detail ??
    section.steps.map((step) => step.title).join(' · ');
  const time =
    localTime(section.start) === localTime(section.end)
      ? localTime(section.start)
      : `${localTime(section.start)}–${localTime(section.end)}`;

  return (
    <li
      className={`group grid cursor-pointer list-none ${
        website
          ? 'grid-cols-[30px_minmax(0,1fr)_113px]'
          : 'grid-cols-[30px_minmax(0,1fr)_auto]'
      } min-h-[110px] items-start gap-x-[14px] gap-y-2 rounded-[3px] border p-[13px] transition-colors duration-150 max-[700px]:grid-cols-[30px_minmax(0,1fr)] ${
        isActive
          ? 'border-[#a7d9d1] bg-tint'
          : 'border-[#e3e9e7] bg-white hover:border-[#cfe4dc] hover:bg-[#f6fbf9]'
      }`}
      data-section-id={section.id}
      role="button"
      tabIndex={disabled ? -1 : 0}
      aria-pressed={isActive}
      onMouseEnter={() => onHover(section.id)}
      onMouseLeave={() => onHover(null)}
      onFocus={() => onHover(section.id)}
      onBlur={() => onHover(null)}
      onClick={() => {
        if (!disabled) onSelect(section.id);
      }}
      onKeyDown={(event) => {
        if (disabled) return;
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          onSelect(section.id);
        }
      }}
    >
      <span
        className="grid h-[30px] w-[30px] place-items-center rounded-full bg-mint font-ui text-[10px] font-bold text-teal"
        aria-hidden="true"
      >
        {String(number).padStart(2, '0')}
      </span>

      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="truncate font-serif text-[17px] leading-[1.2] font-normal tracking-normal text-[#08252a]">
            {section.title}
          </h3>
          {section.badge && (
            <span className="rounded bg-mint px-1.5 py-0.5 font-ui text-[9px] font-semibold text-teal">
              {section.badge.text}
            </span>
          )}
        </div>
        <p className="mt-1 truncate font-ui text-[10px] leading-[1.2] font-medium text-[#697579]">
          {detail}
        </p>
        {section.steps.length > 0 && (
          <p className="mt-1 truncate font-ui text-[10px] leading-[1.2] text-[#697579]">
            {section.steps
              .map((step) =>
                step.detail ? `${step.title} · ${step.detail}` : step.title,
              )
              .join(' · ')}
          </p>
        )}
        {section.warning && (
          <p className="mt-1 font-ui text-[9px] leading-snug text-[#8a6200]">
            {section.warning}
          </p>
        )}
        {onOtherWays && (
          <button
            type="button"
            className="mt-1 inline-flex items-center gap-1 font-ui text-[9px] font-semibold text-teal hover:underline"
            onClick={(event) => {
              event.stopPropagation();
              onOtherWays();
            }}
          >
            <Shuffle size={10} aria-hidden="true" /> Other ways
          </button>
        )}
      </div>

      <div className="flex min-w-0 flex-col items-end gap-[5px] max-[700px]:col-start-2 max-[700px]:mt-1 max-[700px]:items-start">
        <span className="text-right font-ui text-[9px] leading-[1.2] font-medium whitespace-nowrap text-[#08252a]">
          {time}
        </span>
        {website && linkLabel && (
          <a
            href={website}
            target="_blank"
            rel="noreferrer"
            className="flex w-full flex-col gap-[5px] rounded-[10px] border border-[#e3e9e7] bg-white px-[10px] py-[10px] text-left transition-colors hover:border-[#cfe4dc] hover:bg-[#f6fbf9]"
            onClick={(event) => event.stopPropagation()}
            aria-label={`Open the website for ${section.title} in a new tab`}
            title={website}
          >
            <span className="truncate font-ui text-[9px] font-semibold leading-[1.2] text-teal uppercase">
              {referenceLabel ?? section.title}
            </span>
            <span className="truncate font-ui text-[10px] font-medium leading-[1.2] text-[#08252a]">
              {referenceMeta}
            </span>
            <span className="truncate font-ui text-[9px] font-normal leading-[1.2] text-[#697579]">
              {linkLabel}
            </span>
          </a>
        )}
      </div>
    </li>
  );
}

function HintRow({
  hint,
  disabled,
  onAction,
}: {
  hint: DayHint;
  disabled: boolean;
  onAction?: (action: HintAction) => void;
}) {
  return (
    <li
      className="grid list-none grid-cols-[30px_minmax(0,1fr)] gap-x-[14px] rounded-[3px] border border-dashed border-[#b7d5cb] bg-[#f6fbf9] p-[13px]"
      data-hint-id={hint.id}
    >
      <span className="grid h-[30px] w-[30px] place-items-center rounded-full bg-tint text-teal">
        <Info size={14} aria-label="Not planned yet" />
      </span>
      <div className="min-w-0">
        <p className="font-ui text-[13px] font-semibold leading-snug text-[#08252a]">
          {hint.title}
        </p>
        {hint.text && (
          <p className="mt-0.5 font-ui text-[10px] leading-snug text-[#60736d]">
            {hint.text}
          </p>
        )}
        {onAction && hint.actions.length > 0 && (
          <p className="mt-1.5 flex flex-wrap gap-1.5">
            {hint.actions.map((action) => (
              <button
                key={action.label}
                type="button"
                className="inline-flex h-[26px] items-center rounded-full border border-[#b7d5cb] bg-white px-2.5 font-ui text-[9.5px] font-semibold text-teal transition-colors hover:bg-tint disabled:opacity-50"
                disabled={disabled}
                onClick={() => onAction(action)}
              >
                {action.label}
              </button>
            ))}
          </p>
        )}
      </div>
    </li>
  );
}

function IdeaRow({
  section,
  letter,
  isActive,
  disabled,
  onHover,
  onSelect,
  onSetTime,
  onRemove,
}: {
  section: RouteSection;
  letter: string;
  isActive: boolean;
  disabled: boolean;
  onHover: (id: string | null) => void;
  onSelect: (id: string) => void;
  onSetTime?: (item: DayItem, start: string) => void;
  onRemove?: (item: DayItem) => void;
}) {
  const [time, setTime] = useState('');
  const item = section.item;
  if (!item) return null;

  return (
    <div
      className={`grid grid-cols-[30px_minmax(0,1fr)] gap-x-[14px] rounded-[3px] border p-[13px] transition-colors ${
        isActive
          ? 'border-[#a7d9d1] bg-tint'
          : 'border-dashed border-[#b7d5cb] bg-white'
      }`}
      data-section-id={section.id}
      role="button"
      tabIndex={disabled ? -1 : 0}
      onMouseEnter={() => onHover(section.id)}
      onMouseLeave={() => onHover(null)}
      onClick={() => {
        if (!disabled) onSelect(section.id);
      }}
      onKeyDown={(event) => {
        if (disabled) return;
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          onSelect(section.id);
        }
      }}
    >
      <span className="grid h-[30px] w-[30px] place-items-center rounded-full bg-tint font-ui text-[10px] font-bold text-teal">
        {letter}
      </span>
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          <h4 className="truncate font-serif text-[17px] leading-[1.2] text-[#08252a]">
            {section.title}
          </h4>
          {section.badge && (
            <span className="rounded bg-mist px-1.5 py-0.5 font-ui text-[9px] font-semibold text-[#60736d]">
              {section.badge.text}
            </span>
          )}
        </div>
        {section.summary && (
          <p className="mt-1 truncate font-ui text-[10px] leading-[1.2] text-[#697579]">
            {section.summary}
          </p>
        )}
        {(onSetTime || onRemove) && (
          <form
            className="mt-2 flex flex-wrap items-center gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              if (time && onSetTime) onSetTime(item, time);
            }}
          >
            {onSetTime && (
              <label className="flex items-center gap-1.5 font-ui text-[9.5px] font-semibold text-[#60736d]">
                <Clock size={12} aria-hidden="true" />
                <span>When?</span>
                <input
                  type="time"
                  value={time}
                  onChange={(event) => setTime(event.target.value)}
                  disabled={disabled}
                  aria-label={`Time for ${section.title}`}
                  className="h-7 rounded-md border border-line bg-white px-1.5 font-ui text-[10px] text-[#08252a] outline-none focus:border-teal"
                />
              </label>
            )}
            {onSetTime && (
              <button
                type="submit"
                disabled={disabled || time === ''}
                className="inline-flex h-7 items-center rounded-full bg-teal px-2.5 font-ui text-[9.5px] font-semibold text-white disabled:opacity-45"
              >
                Add to the day
              </button>
            )}
            {onRemove && (
              <button
                type="button"
                disabled={disabled}
                className="ml-auto inline-flex h-7 items-center gap-1 rounded-full px-2 font-ui text-[9.5px] font-semibold text-muted hover:bg-mist hover:text-ink disabled:opacity-45"
                aria-label={`Remove ${section.title}`}
                onClick={(event) => {
                  event.stopPropagation();
                  onRemove(item);
                }}
              >
                <Trash2 size={11} aria-hidden="true" /> Remove
              </button>
            )}
          </form>
        )}
      </div>
    </div>
  );
}

function EmptyPlan() {
  const steps = [
    'Tell the assistant where you want to go and when',
    'Choose one of the connections it finds',
    'Say where you start: the way to the airport is planned',
    'Say where you stay: the way from the airport is planned',
  ];
  return (
    <div className={`pt-2 pb-10 ${panelPadding}`}>
      <p className="max-w-[46ch] text-[12.5px] leading-relaxed text-muted">
        Your trip appears here as soon as the assistant has found a connection:
        day by day, from your front door to your accommodation.
      </p>
      <ol className="mt-5 flex flex-col gap-3 p-0">
        {steps.map((text, index) => (
          <li
            key={text}
            className="grid list-none grid-cols-[30px_minmax(0,1fr)] gap-x-3"
          >
            <span className="grid h-[30px] w-[30px] place-items-center rounded-full border border-dashed border-[#b3bcb3] bg-white font-ui text-[10px] font-bold text-muted">
              {index + 1}
            </span>
            <p className="rounded-[3px] border border-dashed border-[#c5ccc4] bg-white/60 px-4 py-2.5 text-[12px] text-muted">
              {text}
            </p>
          </li>
        ))}
      </ol>
    </div>
  );
}

/**
 * Centre panel in the Penpot layout: trip headline and preference chips, the
 * selected day as numbered stop rows, and the fixed bottom day timeline.
 */
export function TripPlanPanel({
  route,
  day,
  activeId,
  busy = false,
  datesLabel,
  travellersLabel,
  budgetLabel,
  overBudget = false,
  onOpenDetails,
  onSelectDay,
  onHover,
  onSelect,
  onAction,
  onSetTime,
  onRemove,
  changeable = [],
  onOtherWays,
  issue = null,
}: Props) {
  const currency = route?.costs?.currency ?? route?.price?.currency ?? 'EUR';
  const dayNumber =
    route && day
      ? route.days.filter((item) => !item.locked).indexOf(day) + 1
      : 0;
  const rows = day
    ? [
        ...day.sections.flatMap((section, index) => [
          ...day.hints
            .filter((hint) => hint.before === section.id)
            .map((hint) => ({ hint, section: null, number: 0 })),
          { hint: null, section, number: index + 1 },
        ]),
        ...day.hints
          .filter(
            (hint) =>
              hint.before === null ||
              !day.sections.some((section) => section.id === hint.before),
          )
          .map((hint) => ({ hint, section: null, number: 0 })),
      ]
    : [];

  const planScroller = useRef<HTMLDivElement>(null);
  const [planThumb, setPlanThumb] = useState<{
    top: number;
    height: number;
  } | null>(null);
  const planDrag = useRef<{ y: number; top: number } | null>(null);

  // The plan uses an overlay scrollbar: it sits centred in the 20 px right gap
  // instead of taking width away from the rows. The native bar is hidden.
  useEffect(() => {
    const element = planScroller.current;
    if (!element) return;
    const update = () => {
      const track = element.clientHeight - 32;
      const scrollable = element.scrollHeight - element.clientHeight;
      if (scrollable <= 0 || track <= 0) {
        setPlanThumb(null);
        return;
      }
      const height = Math.max(
        24,
        (element.clientHeight / element.scrollHeight) * track,
      );
      const top = (element.scrollTop / scrollable) * Math.max(0, track - height);
      setPlanThumb({ top, height });
    };
    update();
    element.addEventListener('scroll', update, { passive: true });
    const observer =
      typeof ResizeObserver === 'undefined'
        ? null
        : new ResizeObserver(update);
    observer?.observe(element);
    return () => {
      element.removeEventListener('scroll', update);
      observer?.disconnect();
    };
  }, [day, issue, rows.length]);

  function startPlanDrag(event: ReactPointerEvent<HTMLDivElement>) {
    const element = planScroller.current;
    if (!element) return;
    planDrag.current = { y: event.clientY, top: element.scrollTop };
    try {
      event.currentTarget.setPointerCapture(event.pointerId);
    } catch {
      // Synthetic pointers and already released ones have no capture.
    }
    event.preventDefault();
  }

  function movePlanDrag(event: ReactPointerEvent<HTMLDivElement>) {
    const element = planScroller.current;
    const start = planDrag.current;
    if (!element || !start) return;
    const track = element.clientHeight - 32;
    const maxScroll = element.scrollHeight - element.clientHeight;
    const thumb = Math.max(
      24,
      (element.clientHeight / element.scrollHeight) * track,
    );
    const ratio = maxScroll / Math.max(1, track - thumb);
    element.scrollTop = start.top + (event.clientY - start.y) * ratio;
  }

  function endPlanDrag(event: ReactPointerEvent<HTMLDivElement>) {
    if (!planDrag.current) return;
    planDrag.current = null;
    try {
      event.currentTarget.releasePointerCapture(event.pointerId);
    } catch {
      // The pointer may already have been released.
    }
  }

  return (
    <section
      className="flex h-full min-h-0 min-w-0 flex-col overflow-hidden border-r border-line bg-canvas max-[1000px]:h-auto max-[1000px]:min-h-[70dvh] max-[1000px]:border-b max-[1000px]:border-r-0"
      aria-label="Trip plan"
    >
      <header className={`shrink-0 pt-[25px] pb-4 ${panelPadding}`}>
        <h2 className="truncate font-ui text-[10px] font-semibold tracking-[1.5px] text-teal uppercase">
          {route ? route.title : 'Your trip'}
        </h2>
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
            {travellersLabel ?? 'Travelers'}
          </button>
          <button
            type="button"
            className={overBudget ? chipAlert : chipButton}
            aria-label="Budget and trip details"
            onClick={onOpenDetails}
          >
            {budgetLabel ?? 'Budget'}
          </button>
        </div>
        {day && (
          <h2 className="mt-4 font-ui text-[36px] leading-[1.2] font-extrabold tracking-normal text-[#08252a]">
            Day {dayNumber}
          </h2>
        )}
      </header>

      <div className="relative min-h-0 flex-1">
        <div
          ref={planScroller}
          className="h-full overflow-y-auto pb-5 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden max-[1000px]:h-auto max-[1000px]:overflow-visible"
        >
        {issue && (
          <div className={`sticky top-0 z-20 bg-canvas pt-1 pb-3 ${panelPadding}`}>
            <div
              className="flex items-start gap-2.5 rounded-[9px] border border-[#e7c4ba] bg-[#fdf4f1] px-3 py-2.5"
              role="alert"
            >
              <TriangleAlert
                size={14}
                className="mt-px shrink-0 text-[#a4462c]"
                aria-hidden="true"
              />
              <div className="min-w-0">
                <p className="m-0 font-ui text-[11px] font-semibold text-[#7a2e1c]">
                  {issueCopy[issue.reason].title}
                </p>
                <p className="mt-0.5 mb-0 font-ui text-[10px] leading-snug text-[#8a4a35]">
                  {issueCopy[issue.reason].text}
                </p>
              </div>
            </div>
          </div>
        )}
        {!route || !day ? (
          <EmptyPlan />
        ) : (
          <div className={`flex flex-col gap-4 ${panelPadding}`}>
            <ol
              className="m-0 flex list-none flex-col gap-4 p-0"
              aria-label={`Day ${dayNumber}`}
            >
              {rows.map((row) =>
                row.section ? (
                  <SectionRow
                    key={row.section.id}
                    section={row.section}
                    number={row.number}
                    activeId={activeId}
                    onHover={onHover}
                    onSelect={onSelect}
                    disabled={busy}
                    onOtherWays={
                      onOtherWays && changeable.includes(row.section.id)
                        ? () => onOtherWays(row.section.id)
                        : undefined
                    }
                  />
                ) : (
                  <HintRow
                    key={row.hint.id}
                    hint={row.hint}
                    disabled={busy}
                    onAction={onAction}
                  />
                ),
              )}
            </ol>

            {day.ideas.length > 0 && (
              <section
                className="rounded-[9px] border border-dashed border-[#b7d5cb] bg-white p-3"
                aria-label="Open ideas"
              >
                <header className="mb-2 flex items-start gap-2 px-1">
                  <Lightbulb
                    size={14}
                    className="mt-0.5 shrink-0 text-teal"
                    aria-hidden="true"
                  />
                  <div className="min-w-0">
                    <h3 className="font-ui text-[11px] font-semibold text-[#08252a]">
                      Open ideas for this day · {day.ideas.length}
                    </h3>
                    <p className="font-ui text-[9.5px] leading-snug text-muted">
                      No time yet, so they are not on the timeline. Pick a time,
                      or tell the assistant when.
                    </p>
                  </div>
                </header>
                <div className="flex flex-col gap-2">
                  {day.ideas.map((section, index) => (
                    <IdeaRow
                      key={section.id}
                      section={section}
                      letter={String.fromCharCode(65 + index)}
                      isActive={activeId === section.id}
                      disabled={busy}
                      onHover={onHover}
                      onSelect={onSelect}
                      onSetTime={onSetTime}
                      onRemove={onRemove}
                    />
                  ))}
                </div>
              </section>
            )}

            <p className="font-ui text-[9px] leading-relaxed text-muted">
              Times are local. Nothing is booked here.
              {route.footnotes.map((note) => ` ${note}`)}
            </p>
          </div>
        )}
        </div>
        {planThumb && (
          <div className="absolute inset-y-1 right-[5px] z-10 flex w-[10px] flex-col items-center">
            <button
              type="button"
              className="grid h-3 w-[10px] place-items-center text-[#b7cec6]"
              aria-label="Scroll the plan up"
              onClick={() => {
                const element = planScroller.current;
                if (element)
                  element.scrollBy({
                    top: -element.clientHeight * 0.8,
                    behavior: 'smooth',
                  });
              }}
            >
              <span
                className="h-0 w-0 border-x-[4px] border-b-[5px] border-x-transparent border-b-current"
                aria-hidden="true"
              />
            </button>
            <div className="relative w-[10px] flex-1">
              <div
                className="absolute left-[2px] w-[6px] cursor-grab rounded-full bg-[#b7cec6] active:cursor-grabbing"
                style={{
                  top: `${planThumb.top}px`,
                  height: `${planThumb.height}px`,
                  touchAction: 'none',
                }}
                onPointerDown={startPlanDrag}
                onPointerMove={movePlanDrag}
                onPointerUp={endPlanDrag}
                onPointerCancel={endPlanDrag}
              />
            </div>
            <button
              type="button"
              className="grid h-3 w-[10px] place-items-center text-[#b7cec6]"
              aria-label="Scroll the plan down"
              onClick={() => {
                const element = planScroller.current;
                if (element)
                  element.scrollBy({
                    top: element.clientHeight * 0.8,
                    behavior: 'smooth',
                  });
              }}
            >
              <span
                className="h-0 w-0 border-x-[4px] border-t-[5px] border-x-transparent border-t-current"
                aria-hidden="true"
              />
            </button>
          </div>
        )}
      </div>

      {route && (
        <DayTimeline
          days={route.days}
          selected={day?.date ?? null}
          currency={currency}
          onSelect={onSelectDay}
        />
      )}
    </section>
  );
}
