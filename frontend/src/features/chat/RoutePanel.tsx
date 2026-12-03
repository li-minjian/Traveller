import {
  AlertTriangle,
  ArrowLeftRight,
  BedDouble,
  Bus,
  Car,
  Clock,
  ExternalLink,
  Footprints,
  Info,
  Lightbulb,
  Lock,
  MapPin,
  Plane,
  Shuffle,
  Trash2,
} from 'lucide-react';
import { useState } from 'react';
import type { DayItem } from '../../api/client';
import { formatAmount, formatMoney, localTime } from './format';
import { placeFee } from './placeText';
import { INFO_COLOR, NUMBER_COLOR, ideaLetter } from './route';
import type { DayHint, HintAction, RouteDay, RouteSection, RouteStep, TripRoute } from './route';

type Props = {
  /** Null until a search found connections. */
  route: TripRoute | null;
  /** "01.–04.12.2026 · 3 nights · 1 traveller", shown next to the title. */
  meta: string | null;
  /** The day whose steps are shown. */
  day: RouteDay | null;
  onSelectDay: (date: string) => void;
  /** A section ID or a step ID: what the map zooms to. */
  activeId: string | null;
  onHover: (id: string | null) => void;
  onSelect: (id: string) => void;
  /** True while a request is on its way: nothing in the plan can be clicked then. */
  busy?: boolean;
  /** A click on what a hint offers: "From my accommodation", "Suggest sights". */
  onAction?: (action: HintAction) => void;
  /** An open idea gets a time, HH:MM. */
  onSetTime?: (item: DayItem, start: string) => void;
  /** An open idea is taken out of the day. */
  onRemove?: (item: DayItem) => void;
  /** The ways to and from an airport that have other answers: section IDs. */
  changeable?: string[];
  /** The question about a way is shown again. */
  onOtherWays?: (sectionId: string) => void;
};

const stepIcons = {
  airport: Clock,
  flight: Plane,
  change: ArrowLeftRight,
  walk: Footprints,
  transit: Bus,
  taxi: Car,
  car: Car,
  stay: BedDouble,
  place: MapPin,
};

const badgeStyles = {
  data: 'bg-[#e3f3e8] text-[#17633d]',
  estimate: 'bg-[#fff0c9] text-[#8a6200]',
  user: 'bg-[#fdf3d8] text-[#7a5600]',
  preview: 'bg-mist text-ink',
};

function dateParts(date: string) {
  const [year, month, day] = date.split('-').map(Number);
  const utc = new Date(Date.UTC(year, month - 1, day));
  const weekday = (length: 'short' | 'long') =>
    new Intl.DateTimeFormat('en-GB', { weekday: length, timeZone: 'UTC' }).format(utc);
  return {
    short: weekday('short'),
    long: weekday('long'),
    dayMonth: `${date.slice(8, 10)}.${date.slice(5, 7)}.`,
    dayOfMonth: date.slice(8, 10),
  };
}

/** The days of the trip side by side; days in between are locked. */
function DayTabs({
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
  return (
    <div
      className="flex gap-2 overflow-x-auto pb-1 [scrollbar-width:thin]"
      role="tablist"
      aria-label="Days of the trip"
    >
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
            title={day.locked ? 'Planning single days comes later' : undefined}
            onClick={() => onSelect(day.date)}
            className={`flex min-w-[96px] shrink-0 flex-col gap-0.5 rounded-xl border px-3 py-2 text-left transition ${
              day.locked
                ? 'cursor-not-allowed border-dashed border-line bg-mist/60 text-muted'
                : isSelected
                  ? 'border-forest bg-forest-soft shadow-[0_0_0_1px_var(--color-forest)]'
                  : 'border-line bg-white hover:border-forest-line hover:bg-forest-soft'
            }`}
          >
            <span className="flex items-center justify-between gap-2 text-[0.82rem] font-bold text-forest-deep">
              <span className={day.locked ? 'text-muted' : ''}>
                {parts.short} {parts.dayOfMonth}.
              </span>
              {day.locked && <Lock size={12} aria-label="Locked" />}
            </span>
            <span className="text-[0.68rem] leading-tight text-muted">
              {day.label}
            </span>
            <span
              className={`text-[0.72rem] font-semibold tabular-nums ${
                day.locked ? 'text-muted' : 'text-forest'
              }`}
            >
              {day.cost !== null ? formatAmount(day.cost, currency) : '–'}
            </span>
          </button>
        );
      })}
    </div>
  );
}

/** One leg inside a section; a click zooms the map to it. */
function StepRow({
  step,
  isActive,
  onHover,
  onSelect,
}: {
  step: RouteStep;
  isActive: boolean;
  onHover: (id: string | null) => void;
  onSelect: (id: string) => void;
}) {
  const Icon = stepIcons[step.kind];
  const moving = !['airport', 'change', 'stay', 'flight'].includes(step.kind);
  return (
    <li className="list-none">
      <button
        type="button"
        className={`grid w-full cursor-pointer grid-cols-[78px_18px_minmax(0,1fr)] items-start gap-2 rounded-md px-2 py-1.5 text-left transition hover:bg-forest-soft ${
          isActive ? 'bg-forest-soft' : ''
        }`}
        data-step-id={step.id}
        aria-pressed={isActive}
        onMouseEnter={() => onHover(step.id)}
        onMouseLeave={() => onHover(null)}
        onFocus={() => onHover(step.id)}
        onBlur={() => onHover(null)}
        onClick={() => onSelect(step.id)}
      >
        <span className="pt-px text-[0.72rem] font-semibold tabular-nums text-muted">
          {step.start === step.end
            ? localTime(step.start)
            : `${localTime(step.start)}–${localTime(step.end)}`}
        </span>
        <Icon size={14} className="mt-0.5 text-muted" aria-hidden="true" />
        <span className="flex min-w-0 flex-col">
          <span className="text-[0.8rem] font-medium leading-snug text-forest-deep">
            {step.title}
          </span>
          {step.kind === 'flight' && (
            <span className="text-[0.72rem] leading-snug text-muted">
              {step.from.name} → {step.to.name}
            </span>
          )}
          {moving && (
            <span className="text-[0.72rem] leading-snug text-muted">
              from {step.from.name}
            </span>
          )}
          {step.detail && (
            <span className="text-[0.72rem] leading-snug text-muted">
              {step.detail}
            </span>
          )}
        </span>
      </button>
    </li>
  );
}

/** A numbered entry on the timeline of a day. */
function SectionRow({
  section,
  number,
  isLast,
  activeId,
  onHover,
  onSelect,
  onOtherWays,
}: {
  section: RouteSection;
  number: number;
  isLast: boolean;
  activeId: string | null;
  onHover: (id: string | null) => void;
  onSelect: (id: string) => void;
  /** Set if this way has other answers to choose from. */
  onOtherWays?: () => void;
}) {
  const isActive = activeId === section.id;
  return (
    <li className="grid list-none grid-cols-[44px_30px_minmax(0,1fr)] gap-x-2">
      <span className="pt-3 text-right text-[0.78rem] font-semibold tabular-nums text-muted">
        {localTime(section.start)}
      </span>
      <span className="relative flex justify-center">
        {/* The line of the timeline runs behind the numbers. */}
        {!isLast && (
          <span
            className="absolute top-9 bottom-[-12px] w-px bg-line"
            aria-hidden="true"
          />
        )}
        <span
          className="relative mt-2 grid h-[26px] w-[26px] place-items-center rounded-full text-[0.74rem] font-bold text-white shadow-sm ring-4 ring-[#fbfbf9]"
          style={{ backgroundColor: NUMBER_COLOR }}
        >
          {number}
        </span>
      </span>
      <div
        className={`mb-3 rounded-xl border bg-white transition ${
          isActive
            ? 'border-forest shadow-md'
            : 'border-line shadow-[0_1px_2px_rgb(0_0_0/0.04)]'
        }`}
      >
        <button
          type="button"
          className="flex w-full cursor-pointer items-start justify-between gap-3 rounded-t-xl px-4 pt-3 pb-2 text-left hover:bg-[#fafbf8]"
          data-section-id={section.id}
          aria-pressed={isActive}
          onMouseEnter={() => onHover(section.id)}
          onMouseLeave={() => onHover(null)}
          onFocus={() => onHover(section.id)}
          onBlur={() => onHover(null)}
          onClick={() => onSelect(section.id)}
        >
          <span className="flex min-w-0 flex-col gap-0.5">
            <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
              <span className="text-[0.95rem] font-bold leading-snug text-forest-deep">
                {section.title}
              </span>
              {section.badge && (
                <span
                  className={`rounded px-1.5 py-0.5 text-[0.64rem] font-semibold ${badgeStyles[section.badge.tone]}`}
                >
                  {section.badge.text}
                </span>
              )}
            </span>
            {section.summary && (
              <span className="text-[0.76rem] leading-snug text-muted">
                {section.summary}
              </span>
            )}
          </span>
          <span className="shrink-0 pt-0.5 text-[0.86rem] font-bold tabular-nums text-forest-deep">
            {section.price ? formatMoney(section.price) : ''}
          </span>
        </button>
        {section.warning && (
          <p className="m-0 flex items-start gap-1.5 border-t border-[#f0d9a8] bg-[#fff8e6] px-4 py-2 text-[0.74rem] leading-snug text-[#7a5200]">
            <AlertTriangle size={13} className="mt-0.5 shrink-0" aria-hidden="true" />
            {section.warning}
          </p>
        )}
        {section.links && (
          <p className="m-0 flex flex-wrap gap-x-3 gap-y-1 border-t border-line/70 px-4 py-2 text-[0.74rem]">
            {section.links.map((link) => (
              <a
                key={link.label}
                href={link.url}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 font-semibold text-forest underline-offset-2 hover:underline"
              >
                {link.label} <ExternalLink size={11} aria-hidden="true" />
              </a>
            ))}
          </p>
        )}
        {section.item ? (
          <PlaceBody section={section} />
        ) : (
          <ol className="m-0 flex flex-col border-t border-line/70 px-2 py-1.5">
            {section.steps.map((step) => (
              <StepRow
                key={step.id}
                step={step}
                isActive={activeId === step.id}
                onHover={onHover}
                onSelect={onSelect}
              />
            ))}
          </ol>
        )}
        {onOtherWays && (
          <p className="m-0 border-t border-line/70 px-4 py-1.5">
            <button
              type="button"
              className="inline-flex items-center gap-1.5 rounded-full px-2 py-1 text-[0.74rem] font-semibold text-forest hover:bg-forest-soft"
              onClick={onOtherWays}
            >
              <Shuffle size={12} aria-hidden="true" /> Other ways
            </button>
          </p>
        )}
      </div>
    </li>
  );
}

const hintButton =
  'inline-flex items-center gap-1 rounded-full border border-[#9dbfe3] bg-white px-2.5 py-1 text-[0.74rem] font-semibold text-[#17497f] hover:bg-[#e3effb] disabled:opacity-50';

/**
 * Something that is not planned, at its place on the timeline: an info sign
 * where an entry has its number, and a dashed line, because nothing is fixed.
 */
function HintRow({
  hint,
  isLast,
  disabled,
  onAction,
}: {
  hint: DayHint;
  isLast: boolean;
  disabled: boolean;
  onAction?: (action: HintAction) => void;
}) {
  return (
    <li className="grid list-none grid-cols-[44px_30px_minmax(0,1fr)] gap-x-2" data-hint-id={hint.id}>
      <span />
      <span className="relative flex justify-center">
        {!isLast && (
          <span
            className="absolute top-9 bottom-[-12px] border-l border-dashed border-[#9dbfe3]"
            aria-hidden="true"
          />
        )}
        <span
          className="relative mt-2 grid h-[26px] w-[26px] place-items-center rounded-full text-white shadow-sm ring-4 ring-[#fbfbf9]"
          style={{ backgroundColor: INFO_COLOR }}
        >
          <Info size={15} aria-label="Not planned yet" />
        </span>
      </span>
      <div
        role="note"
        className="mb-3 flex flex-col gap-1 rounded-xl border border-[#c4dbf3] bg-[#f1f7fd] px-4 py-2.5"
      >
        <p className="m-0 text-[0.86rem] font-bold leading-snug text-[#17497f]">{hint.title}</p>
        {hint.text && (
          <p className="m-0 text-[0.78rem] leading-snug text-[#3c5a78]">{hint.text}</p>
        )}
        {onAction && hint.actions.length > 0 && (
          <p className="m-0 mt-1 flex flex-wrap gap-1.5">
            {hint.actions.map((action) => (
              <button
                key={action.label}
                type="button"
                className={hintButton}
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

/**
 * An entry of the day without a time: a card with what is known about the
 * place and a time to pick. The time goes to the assistant as a message, which
 * puts the entry on the timeline and plans its ways.
 */
function IdeaCard({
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
    <li
      className={`list-none rounded-xl border bg-white transition ${
        isActive ? 'border-[#1d5fa8] shadow-md' : 'border-[#c4dbf3]'
      }`}
    >
      <button
        type="button"
        className="flex w-full cursor-pointer items-start gap-2.5 rounded-t-xl px-3.5 pt-2.5 pb-2 text-left hover:bg-[#f6fafe]"
        data-section-id={section.id}
        aria-pressed={isActive}
        onMouseEnter={() => onHover(section.id)}
        onMouseLeave={() => onHover(null)}
        onFocus={() => onHover(section.id)}
        onBlur={() => onHover(null)}
        onClick={() => onSelect(section.id)}
      >
        <span
          className="mt-0.5 grid h-[22px] w-[22px] shrink-0 place-items-center rounded-full text-[0.7rem] font-bold text-white"
          style={{ backgroundColor: INFO_COLOR }}
          aria-hidden="true"
        >
          {letter}
        </span>
        <span className="flex min-w-0 flex-col gap-0.5">
          <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className="text-[0.9rem] font-bold leading-snug text-forest-deep">
              {section.title}
            </span>
            {section.badge && (
              <span
                className={`rounded px-1.5 py-0.5 text-[0.64rem] font-semibold ${badgeStyles[section.badge.tone]}`}
              >
                {section.badge.text}
              </span>
            )}
          </span>
          {section.summary && (
            <span className="text-[0.76rem] leading-snug text-muted">{section.summary}</span>
          )}
        </span>
      </button>
      <PlaceBody section={section} />
      {(onSetTime || onRemove) && (
        <form
          className="flex flex-wrap items-center gap-2 border-t border-[#dbe8f6] px-3.5 py-2"
          onSubmit={(event) => {
            event.preventDefault();
            if (time && onSetTime) onSetTime(item, time);
          }}
        >
          {onSetTime && (
            <>
              <label className="flex items-center gap-1.5 text-[0.74rem] font-semibold text-[#3c5a78]">
                <Clock size={13} aria-hidden="true" />
                <span>When?</span>
                <input
                  type="time"
                  value={time}
                  onChange={(event) => setTime(event.target.value)}
                  disabled={disabled}
                  aria-label={`Time for ${section.title}`}
                  className="min-h-7 rounded-md border border-[#c4dbf3] bg-white px-1.5 py-0.5 text-[0.78rem] tabular-nums text-forest-deep outline-none focus:border-[#1d5fa8]"
                />
              </label>
              <button
                type="submit"
                disabled={disabled || time === ''}
                className="inline-flex min-h-7 items-center gap-1 rounded-full px-3 py-1 text-[0.74rem] font-semibold text-white disabled:opacity-45"
                style={{ backgroundColor: INFO_COLOR }}
              >
                Add to the day
              </button>
            </>
          )}
          {onRemove && (
            <button
              type="button"
              disabled={disabled}
              className="ml-auto inline-flex min-h-7 items-center gap-1 rounded-full px-2 py-1 text-[0.74rem] font-semibold text-muted hover:bg-mist hover:text-ink disabled:opacity-45"
              aria-label={`Remove ${section.title}`}
              onClick={() => onRemove(item)}
            >
              <Trash2 size={12} aria-hidden="true" /> Remove
            </button>
          )}
        </form>
      )}
    </li>
  );
}

/** A sight, a restaurant or an appointment: picture, text, hours and links, where known. */
function PlaceBody({ section }: { section: RouteSection }) {
  const place = section.item?.place ?? {};
  const end = section.item?.end;
  const facts = [
    !section.untimed && end ? `until ${end}` : null,
    place.opening_hours ? `Open: ${place.opening_hours}` : null,
    section.item?.kind === 'sight' ? placeFee(place) : null,
  ].filter((fact): fact is string => Boolean(fact));
  if (!place.image_url && !place.description && facts.length === 0 && !place.website && !place.wikipedia_url)
    return null;
  return (
    <div className="flex gap-3 border-t border-line/70 px-4 py-3">
      {place.image_url && (
        <img
          src={place.image_url}
          alt=""
          loading="lazy"
          referrerPolicy="no-referrer"
          className="h-[84px] w-[112px] shrink-0 rounded-lg object-cover"
        />
      )}
      <div className="flex min-w-0 flex-col gap-1">
        {place.description && (
          <p className="m-0 line-clamp-3 text-[0.78rem] leading-snug text-ink">
            {place.description}
          </p>
        )}
        {facts.length > 0 && (
          <p className="m-0 flex items-start gap-1 text-[0.74rem] leading-snug text-muted">
            <Clock size={12} className="mt-0.5 shrink-0" aria-hidden="true" />
            <span className="min-w-0 [overflow-wrap:anywhere]">{facts.join(' · ')}</span>
          </p>
        )}
        {(place.website || place.wikipedia_url) && (
          <p className="m-0 flex flex-wrap gap-x-3 gap-y-1 text-[0.74rem]">
            {place.website && (
              <a
                href={place.website}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 font-semibold text-forest underline-offset-2 hover:underline"
              >
                Website <ExternalLink size={11} aria-hidden="true" />
              </a>
            )}
            {place.wikipedia_url && (
              <a
                href={place.wikipedia_url}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 font-semibold text-forest underline-offset-2 hover:underline"
              >
                Wikipedia <ExternalLink size={11} aria-hidden="true" />
              </a>
            )}
          </p>
        )}
      </div>
    </div>
  );
}

const firstSteps = [
  'Tell the assistant where you want to go and when',
  'Choose one of the flights it finds',
  'Say where you start: the way to the airport is planned',
  'Say where you stay: the way from the airport is planned',
];

/** The centre before any search: what will appear here, step by step. */
function EmptyPlan() {
  return (
    <div className="px-6 pt-2 pb-10 max-[680px]:px-4">
      <p className="mb-5 max-w-[46ch] text-[0.9rem] leading-relaxed text-muted">
        Your trip appears here as soon as the assistant has found a connection:
        day by day, from your front door to your accommodation.
      </p>
      <ol className="m-0 flex flex-col p-0">
        {firstSteps.map((text, index) => (
          <li
            key={text}
            className="grid list-none grid-cols-[30px_minmax(0,1fr)] gap-x-3"
          >
            <span className="relative flex justify-center">
              {index < firstSteps.length - 1 && (
                <span
                  className="absolute top-8 bottom-[-10px] w-px bg-line"
                  aria-hidden="true"
                />
              )}
              <span className="relative mt-1.5 grid h-[26px] w-[26px] place-items-center rounded-full border border-dashed border-[#b3bcb3] bg-white text-[0.74rem] font-bold text-muted">
                {index + 1}
              </span>
            </span>
            <p className="m-0 mb-3 rounded-xl border border-dashed border-[#c5ccc4] bg-white/60 px-4 py-2.5 text-[0.84rem] text-muted">
              {text}
            </p>
          </li>
        ))}
      </ol>
    </div>
  );
}

/**
 * Centre panel: the trip as a plan. The days run side by side at the top; the
 * chosen day shows its numbered sections on a timeline, each with its legs.
 * Hovering or clicking a section or a leg makes the map zoom to it.
 */
export function RoutePanel({
  route,
  meta,
  day,
  onSelectDay,
  activeId,
  onHover,
  onSelect,
  busy = false,
  onAction,
  onSetTime,
  onRemove,
  changeable = [],
  onOtherWays,
}: Props) {
  const currency = route?.costs?.currency ?? route?.price?.currency ?? 'EUR';
  const roundTrip = route?.days.some((item) => item.label === 'Return') ?? false;
  const number =
    route && day ? route.days.filter((item) => !item.locked).indexOf(day) + 1 : 0;
  const parts = day ? dateParts(day.date) : null;
  // The timeline: the entries with their numbers, and each hint above the entry it belongs to.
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
              hint.before === null || !day.sections.some((section) => section.id === hint.before),
          )
          .map((hint) => ({ hint, section: null, number: 0 })),
      ]
    : [];

  return (
    <section
      className="flex h-full min-h-0 min-w-0 flex-col overflow-hidden border-r border-line bg-canvas max-[1000px]:h-auto max-[1000px]:min-h-[60dvh] max-[1000px]:border-b max-[1000px]:border-r-0"
      aria-label="Trip steps"
    >
      <div className="shrink-0 px-6 pt-6 pb-4 max-[680px]:px-4 max-[680px]:pt-[18px]">
        <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
          <h2 className="m-0 font-display text-[1.9rem] font-semibold leading-tight tracking-[-0.01em] text-forest">
            {route
              ? roundTrip
                ? route.title.replace('→', '⇄')
                : route.title
              : 'Your trip'}
          </h2>
          {meta && <p className="m-0 text-[0.78rem] text-muted">{meta}</p>}
        </div>
        {route && (
          <>
            <p className="mt-2 mb-3 flex flex-wrap items-center gap-x-3 gap-y-1 text-[0.8rem] text-ink">
              {!route.chosen && (
                <span className="rounded bg-mist px-1.5 py-0.5 text-[0.7rem] font-semibold text-ink">
                  Preview
                </span>
              )}
              {route.estimated && (
                <span className="rounded bg-[#fff0c9] px-1.5 py-0.5 text-[0.7rem] font-semibold text-[#8a6200]">
                  Estimated price
                </span>
              )}
              {route.simulated && (
                <span className="rounded bg-forest-soft px-1.5 py-0.5 text-[0.7rem] font-semibold text-forest">
                  Simulated flight
                </span>
              )}
              {route.bookingUrl && (
                <a
                  href={route.bookingUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 font-semibold text-forest underline-offset-2 hover:underline"
                >
                  Check price and book <ExternalLink size={13} aria-hidden="true" />
                </a>
              )}
            </p>
            <DayTabs
              days={route.days}
              selected={day?.date ?? null}
              currency={currency}
              onSelect={onSelectDay}
            />
          </>
        )}
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto [scrollbar-gutter:stable] max-[1000px]:overflow-visible">
        {!route || !day || !parts ? (
          <EmptyPlan />
        ) : (
          <div className="px-6 pt-2 pb-10 max-[680px]:px-4 max-[680px]:pb-7">
            <div className="mb-4 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
              <h3 className="m-0 font-ui text-[22px] font-extrabold tracking-[-0.01em] text-[#08252a]">
                Day {number} · {parts.long}, {parts.dayMonth} · {day.label}
              </h3>
              <p className="m-0 text-[0.78rem] text-muted">
                {day.sections.length}{' '}
                {day.sections.length === 1 ? 'entry' : 'entries'}
                {day.ideas.length > 0 &&
                  ` · ${day.ideas.length} open ${day.ideas.length === 1 ? 'idea' : 'ideas'}`}
                {day.cost !== null && ` · ${formatAmount(day.cost, currency)}`}
              </p>
            </div>
            <ol className="m-0 flex flex-col p-0" aria-label={`Day ${number}`}>
              {rows.map((row, index) =>
                row.section ? (
                  <SectionRow
                    key={row.section.id}
                    section={row.section}
                    number={row.number}
                    isLast={index === rows.length - 1}
                    activeId={activeId}
                    onHover={onHover}
                    onSelect={onSelect}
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
                    isLast={index === rows.length - 1}
                    disabled={busy}
                    onAction={onAction}
                  />
                ),
              )}
            </ol>
            {day.ideas.length > 0 && (
              <section
                className="mt-2 mb-4 rounded-2xl border border-[#c4dbf3] bg-[#f1f7fd] p-3"
                aria-label="Open ideas"
              >
                <header className="mb-2.5 flex items-start gap-2 px-1">
                  <Lightbulb
                    size={16}
                    className="mt-0.5 shrink-0"
                    style={{ color: INFO_COLOR }}
                    aria-hidden="true"
                  />
                  <div className="min-w-0">
                    <h4 className="m-0 font-sans text-[0.9rem] font-bold text-[#17497f]">
                      Open ideas for this day · {day.ideas.length}
                    </h4>
                    <p className="m-0 text-[0.76rem] leading-snug text-[#3c5a78]">
                      No time yet, so they are not on the timeline and no way is planned for
                      them. Pick a time, or tell the assistant when.
                    </p>
                  </div>
                </header>
                <ul className="m-0 flex flex-col gap-2 p-0">
                  {day.ideas.map((section, index) => (
                    <IdeaCard
                      key={section.id}
                      section={section}
                      letter={ideaLetter(index)}
                      isActive={activeId === section.id}
                      disabled={busy}
                      onHover={onHover}
                      onSelect={onSelect}
                      onSetTime={onSetTime}
                      onRemove={onRemove}
                    />
                  ))}
                </ul>
              </section>
            )}
            <p className="mt-1 text-[0.72rem] leading-relaxed text-muted">
              Times are local. Nothing is booked here.
              {route.footnotes.map((note) => ` ${note}`)}
            </p>
          </div>
        )}
      </div>
    </section>
  );
}
