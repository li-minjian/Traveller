import {
  AlertTriangle,
  ArrowLeftRight,
  BedDouble,
  Bus,
  Car,
  Clock,
  ExternalLink,
  Footprints,
  Lock,
  MapPin,
  Plane,
} from 'lucide-react';
import { formatAmount, formatMoney, localTime } from './format';
import { placeFee } from './placeText';
import { SECTION_COLORS } from './route';
import type { RouteDay, RouteSection, RouteStep, TripRoute } from './route';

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
}: {
  section: RouteSection;
  number: number;
  isLast: boolean;
  activeId: string | null;
  onHover: (id: string | null) => void;
  onSelect: (id: string) => void;
}) {
  const isActive = activeId === section.id;
  return (
    <li className="grid list-none grid-cols-[44px_30px_minmax(0,1fr)] gap-x-2">
      <span className="pt-3 text-right text-[0.78rem] font-semibold tabular-nums text-muted">
        {section.untimed ? '–' : localTime(section.start)}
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
          style={{ backgroundColor: SECTION_COLORS[section.kind] }}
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
      </div>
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

/** What is not planned yet, as a dashed card at the end of the timeline. */
function Missing({ text }: { text: string }) {
  return (
    <li className="grid list-none grid-cols-[44px_30px_minmax(0,1fr)] gap-x-2">
      <span />
      <span />
      <p className="m-0 mb-3 rounded-xl border border-dashed border-[#c5ccc4] bg-white/60 px-4 py-2.5 text-center text-[0.78rem] text-muted">
        {text}
      </p>
    </li>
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
}: Props) {
  const currency = route?.costs?.currency ?? route?.price?.currency ?? 'EUR';
  const roundTrip = route?.days.some((item) => item.label === 'Return') ?? false;
  const number =
    route && day ? route.days.filter((item) => !item.locked).indexOf(day) + 1 : 0;
  const parts = day ? dateParts(day.date) : null;

  return (
    <section
      className="flex h-full min-h-0 min-w-0 flex-col overflow-hidden border-r border-line bg-[#fbfbf9] max-[1000px]:h-auto max-[1000px]:min-h-[60dvh] max-[1000px]:border-b max-[1000px]:border-r-0"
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
              <h3 className="m-0 font-sans text-[1rem] font-bold text-forest-deep">
                Day {number} · {parts.long}, {parts.dayMonth} · {day.label}
              </h3>
              <p className="m-0 text-[0.78rem] text-muted">
                {day.sections.length}{' '}
                {day.sections.length === 1 ? 'entry' : 'entries'}
                {day.cost !== null && ` · ${formatAmount(day.cost, currency)}`}
              </p>
            </div>
            <ol className="m-0 flex flex-col p-0" aria-label={`Day ${number}`}>
              {day.sections.map((section, index) => (
                <SectionRow
                  key={section.id}
                  section={section}
                  number={index + 1}
                  isLast={index === day.sections.length - 1}
                  activeId={activeId}
                  onHover={onHover}
                  onSelect={onSelect}
                />
              ))}
              {/* What is missing belongs to the day of the outbound flight. */}
              {(day.label === 'Outbound' || day.label === 'Travel day') &&
                route.notes.map((note) => <Missing key={note} text={note} />)}
              {day.label === 'Return' && (
                <Missing text="The ways on the return day are not planned yet." />
              )}
              {day.label === 'Free' && (
                <Missing text="Nothing planned for this day yet. Ask the assistant what to see or where to eat, or tell it your own appointments." />
              )}
            </ol>
            <p className="mt-1 text-[0.72rem] leading-relaxed text-muted">
              Times are local. Nothing is booked here.
            </p>
          </div>
        )}
      </div>
    </section>
  );
}
