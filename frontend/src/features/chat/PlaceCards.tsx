import { BedDouble, Check, Clock, ExternalLink, Landmark, Phone, Plus, Utensils } from 'lucide-react';
import type { PlaceInfo, PlaceSuggestions } from '../../api/client';
import { formatDistance, placeFee, placeKind } from './placeText';

type Props = {
  suggestions: PlaceSuggestions;
  /** IDs of places that are already in the day the list is for, or the chosen accommodation. */
  addedIds: Set<string>;
  disabled: boolean;
  onAdd: (place: PlaceInfo) => void;
};

function Picture({ place }: { place: PlaceInfo }) {
  if (place.image_url)
    return (
      <img
        src={place.image_url}
        alt=""
        loading="lazy"
        referrerPolicy="no-referrer"
        className="h-[72px] w-[72px] shrink-0 rounded-lg object-cover"
      />
    );
  // No picture: restaurants and accommodation never have one, and not every sight has an article.
  const food = place.kind === 'restaurant';
  const stay = place.kind === 'accommodation';
  const tone = food
    ? 'bg-[#fdeee6] text-[#b4400f]'
    : stay
      ? 'bg-[#e6f2ea] text-[#1f7a4d]'
      : 'bg-[#e3f1f1] text-[#0f6e6e]';
  return (
    <span
      className={`grid h-[72px] w-[72px] shrink-0 place-items-center rounded-lg ${tone}`}
      aria-hidden="true"
    >
      {food ? <Utensils size={24} /> : stay ? <BedDouble size={24} /> : <Landmark size={24} />}
    </span>
  );
}

function Card({
  place,
  number,
  added,
  disabled,
  onAdd,
}: {
  place: PlaceInfo;
  number: number;
  added: boolean;
  disabled: boolean;
  onAdd: (place: PlaceInfo) => void;
}) {
  const meta = [placeKind(place), formatDistance(place.distance_m)].filter(Boolean).join(' · ');
  const fee = placeFee(place);
  const stay = place.kind === 'accommodation';
  return (
    <li
      className={`list-none rounded-lg border bg-white p-2.5 ${added ? 'border-forest' : 'border-line'}`}
      data-place-id={place.id}
    >
      <div className="flex gap-2.5">
        <Picture place={place} />
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          <p className="m-0 flex items-start gap-1.5 text-[0.86rem] font-bold leading-snug text-forest-deep">
            <span
              className="mt-px grid h-5 w-5 shrink-0 place-items-center rounded-full bg-forest text-[0.66rem] font-bold text-white"
              aria-label={`Place ${number}`}
            >
              {number}
            </span>
            <span className="min-w-0 [overflow-wrap:anywhere]">{place.name}</span>
          </p>
          <p className="m-0 text-[0.74rem] leading-snug text-muted">{meta}</p>
          {stay && place.address && (
            <p className="m-0 text-[0.72rem] leading-snug text-ink [overflow-wrap:anywhere]">
              {place.address}
            </p>
          )}
          {stay && place.phone && (
            <p className="m-0 flex items-center gap-1 text-[0.72rem] leading-snug text-ink">
              <Phone size={11} className="shrink-0 text-muted" aria-hidden="true" />
              {place.phone}
            </p>
          )}
          {(place.opening_hours || fee) && (
            <p className="m-0 flex items-start gap-1 text-[0.72rem] leading-snug text-ink">
              <Clock size={12} className="mt-0.5 shrink-0 text-muted" aria-hidden="true" />
              <span className="min-w-0 [overflow-wrap:anywhere]">
                {[place.opening_hours, fee].filter(Boolean).join(' · ')}
              </span>
            </p>
          )}
        </div>
      </div>
      {place.description && (
        <p className="mt-2 mb-0 line-clamp-3 text-[0.76rem] leading-snug text-ink">
          {place.description}
        </p>
      )}
      <p className="mt-2 mb-0 flex flex-wrap items-center gap-x-3 gap-y-1.5 border-t border-line pt-2">
        <button
          type="button"
          className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-[0.7rem] font-semibold ${
            added
              ? 'border-forest bg-forest text-white'
              : 'border-[#b3c1b8] bg-white text-forest-deep hover:bg-forest-soft'
          }`}
          disabled={disabled || added}
          onClick={() => onAdd(place)}
        >
          {added ? <Check size={12} aria-hidden="true" /> : <Plus size={12} aria-hidden="true" />}
          {stay ? (added ? 'Your accommodation' : 'Stay here') : added ? 'In your day' : 'Add to day'}
        </button>
        {place.website && (
          <a
            href={place.website}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1 text-[0.7rem] font-semibold text-forest underline-offset-2 hover:underline"
          >
            Website <ExternalLink size={11} aria-hidden="true" />
          </a>
        )}
        {place.wikipedia_url && (
          <a
            href={place.wikipedia_url}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1 text-[0.7rem] font-semibold text-forest underline-offset-2 hover:underline"
          >
            Wikipedia <ExternalLink size={11} aria-hidden="true" />
          </a>
        )}
        {place.price_url && (
          <a
            href={place.price_url}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1 text-[0.7rem] font-semibold text-forest underline-offset-2 hover:underline"
            title="Opens a search on Booking.com for your nights. Nothing is booked from here."
          >
            Check prices <ExternalLink size={11} aria-hidden="true" />
          </a>
        )}
      </p>
    </li>
  );
}

/**
 * The sights, restaurants or places to stay the agent offers, as cards below
 * its answer. The numbers are those the user can name in the chat ("Nummer 2
 * um 19 Uhr").
 */
export function PlaceCards({ suggestions, addedIds, disabled, onAdd }: Props) {
  return (
    <div className="flex min-w-0 flex-col gap-2">
      <ul className="m-0 flex flex-col gap-2 p-0" aria-label="Suggested places">
        {suggestions.places.map((place, index) => (
          <Card
            key={place.id}
            place={place}
            number={index + 1}
            added={addedIds.has(place.id)}
            disabled={disabled}
            onAdd={onAdd}
          />
        ))}
      </ul>
      <p className="m-0 text-[0.66rem] leading-snug text-muted">
        {suggestions.kind === 'accommodation'
          ? 'Places: © OpenStreetMap contributors. This data has no prices, no free rooms and no ratings; "Check prices" opens a search on Booking.com.'
          : 'Places: © OpenStreetMap contributors. Texts and pictures: Wikipedia. There are no ratings in this data.'}
      </p>
    </div>
  );
}
