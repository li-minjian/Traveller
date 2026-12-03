import { TriangleAlert } from 'lucide-react';
import type {
  FlightPart,
  Journey,
  JourneyReview,
  SearchResult,
} from '../../api/client';
import {
  formatDuration,
  formatMoney,
  formatStops,
  localDate,
  localTime,
} from './format';

/**
 * Lets the user choose one connection. `chosen` is true once the backend
 * stored the choice; before that the selected one is only a preview.
 */
type Selection = {
  selectedId: string | null;
  chosen: boolean;
  disabled?: boolean;
  onSelect: (journey: Journey) => void;
};

/** Journey cards below an assistant message that carries a search result. */
export function Results({
  result,
  selection,
}: {
  result: SearchResult;
  selection?: Selection;
}) {
  const closest =
    result.status === 'no_results' ? result.no_results?.closest_journey : null;

  return (
    <div className="flex min-w-0 flex-col gap-2">
      {result.journeys.length > 0 && (
        <JourneyList
          journeys={result.journeys}
          review={result.review}
          selection={selection}
          numbered
        />
      )}
      {closest && (
        <div className="flex min-w-0 flex-col gap-1.5">
          <h3 className="m-0 font-sans text-[0.8rem] font-bold text-forest-deep">
            Closest match (outside your criteria)
          </h3>
          <JourneyList journeys={[closest]} review={result.review} />
        </div>
      )}
      {result.alternative && (
        <div className="flex min-w-0 flex-col gap-1.5">
          <h3 className="m-0 font-sans text-[0.8rem] font-bold text-forest-deep">
            Alternative
          </h3>
          <p className="text-[0.72rem] leading-snug text-muted">
            {result.alternative.description}
          </p>
          <JourneyList
            journeys={result.alternative.journeys}
            review={result.alternative.review}
            selection={selection}
            numbered
          />
        </div>
      )}
    </div>
  );
}

function JourneyList({
  journeys,
  review,
  selection,
  numbered = false,
}: {
  journeys: Journey[];
  review: Record<string, JourneyReview>;
  selection?: Selection;
  /** The number the user can name in the chat: "I take the second". */
  numbered?: boolean;
}) {
  return (
    <ul className="flex min-w-0 flex-col gap-2 p-0">
      {journeys.map((journey, index) => (
        <JourneyCard
          key={journey.id}
          journey={journey}
          review={review[journey.id]}
          selection={selection}
          number={numbered ? index + 1 : null}
        />
      ))}
    </ul>
  );
}

function JourneyCard({
  journey,
  review,
  selection,
  number = null,
}: {
  journey: Journey;
  review: JourneyReview | undefined;
  selection?: Selection;
  number?: number | null;
}) {
  const { tags = [], warnings = [] } = review ?? {};
  const selected = selection?.selectedId === journey.id;
  const offers = [...journey.offers, ...(journey.inbound?.offers ?? [])];
  const estimated = offers.some((offer) => offer.is_price_estimate === true);
  const bookingUrl = offers.find((offer) => offer.booking_url)?.booking_url;
  // Results stored before return flights existed lack both fields.
  const inbound = journey.inbound ?? null;
  const total = journey.total_price ?? (inbound ? null : journey.price);

  return (
    <li
      className={`min-w-0 list-none rounded-lg border bg-white p-2.5 text-[0.72rem] ${
        selected ? 'border-forest shadow-sm' : 'border-line'
      }`}
    >
      <div className="flex flex-wrap items-start justify-between gap-1.5">
        <p className="m-0 flex flex-wrap items-center text-[0.85rem] font-bold text-forest-deep">
          {number !== null && (
            <span
              className="mr-2 grid h-5 w-5 place-items-center rounded-full bg-forest text-[0.66rem] font-bold text-white"
              aria-label={`Connection ${number}`}
            >
              {number}
            </span>
          )}
          <strong>{total ? formatMoney(total) : 'No price'}</strong>
          {inbound && (
            <span className="ml-1 text-[0.68rem] font-normal text-muted">
              both flights
            </span>
          )}
          {estimated && (
            <span className="ml-1.5 rounded bg-[#fff0c9] px-1.5 py-0.5 text-[0.62rem] font-semibold text-[#8a6200]">
              Estimated price
            </span>
          )}
        </p>
        {tags.length > 0 && (
          <p className="m-0 flex flex-wrap gap-1">
            {tags.map((tag) => (
              <span
                key={tag}
                className="rounded bg-forest-soft px-1.5 py-0.5 text-[0.64rem] font-semibold text-forest"
              >
                {tag}
              </span>
            ))}
          </p>
        )}
      </div>

      {inbound ? (
        <>
          <Flight label="Outbound" part={journey} showPrice />
          <Flight label="Return" part={inbound} showPrice />
        </>
      ) : (
        <Flight part={journey} />
      )}

      {warnings.map((warning) => (
        <p
          key={warning}
          className="mt-1.5 flex items-start gap-1 text-[0.68rem] leading-snug text-[#7a2e1c]"
        >
          <TriangleAlert size={14} aria-hidden="true" />
          <span>{warning}</span>
        </p>
      ))}

      {(selection || bookingUrl) && (
        <p className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line pt-2">
          {selection && (
            <button
              type="button"
              className={`rounded-full border px-2.5 py-1 text-[0.68rem] font-semibold ${
                selected
                  ? 'border-forest bg-forest text-white'
                  : 'border-[#b3c1b8] bg-white text-forest-deep hover:bg-forest-soft'
              }`}
              aria-pressed={selected}
              disabled={selection.disabled}
              onClick={() => selection.onSelect(journey)}
            >
              {selected
                ? selection.chosen
                  ? 'Chosen'
                  : 'Shown in plan and map'
                : selection.chosen || selection.selectedId === null
                  ? 'Choose this connection'
                  : 'Show in plan and map'}
            </button>
          )}
          {bookingUrl && (
            <a
              href={bookingUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="text-[0.68rem] font-semibold text-forest underline-offset-2 hover:underline"
            >
              Check price and book
            </a>
          )}
        </p>
      )}
    </li>
  );
}

/** One direction: date, duration, stops and the legs. */
function Flight({
  label,
  part,
  showPrice = false,
}: {
  label?: string;
  part: FlightPart;
  showPrice?: boolean;
}) {
  const first = part.legs[0];
  const simulated = part.offers?.some((offer) => offer.provider === 'dummy');
  return (
    <div className="mt-2 border-t border-line pt-2">
      <p className="m-0 flex flex-wrap gap-x-2 gap-y-0.5 text-[0.68rem] text-muted">
        {label && (
          <span className="font-semibold text-forest">{label}</span>
        )}
        {simulated && (
          <span className="font-semibold text-forest">Simulated flight</span>
        )}
        {first && <span>{localDate(first.departure)}</span>}
        <span>{formatDuration(part.duration_minutes)}</span>
        <span>{formatStops(part.stops)}</span>
        {showPrice && part.price && (
          <span className="font-semibold text-forest-deep">
            {formatMoney(part.price)}
          </span>
        )}
      </p>
      <ol className="mt-1 ml-4 list-disc space-y-0.5 p-0 text-[0.68rem] leading-snug text-ink">
        {part.legs.map((leg, index) => (
          <li key={index}>
            <span className="font-semibold text-forest-deep">
              {localTime(leg.departure)}
            </span>{' '}
            {leg.origin}
            {leg.origin_stop?.code && ` (${leg.origin_stop.code})`} →{' '}
            <span className="font-semibold text-forest-deep">
              {localTime(leg.arrival)}
            </span>{' '}
            {leg.destination}
            {leg.destination_stop?.code && ` (${leg.destination_stop.code})`}
            {leg.carrier && (
              <span className="text-muted"> · {leg.carrier}</span>
            )}
            {leg.number && (
              <span className="text-muted"> · {leg.number}</span>
            )}
          </li>
        ))}
      </ol>
    </div>
  );
}
