import type { Money } from '../../api/client';
import { formatAmount } from './format';
import type { TripCosts } from './route';

type Props = {
  costs: TripCosts | null;
  /** The budget from the trip state, if the user named one. */
  budget: Money | null;
};

const FLIGHTS = '#2f6db5';
const WAYS = '#c98a04';

function Row({
  color,
  label,
  value,
}: {
  color: string;
  label: string;
  value: string;
}) {
  return (
    <li className="flex list-none items-center justify-between gap-3 text-[0.8rem]">
      <span className="flex min-w-0 items-center gap-2 text-ink">
        <span
          className="h-2 w-2 shrink-0 rounded-full"
          style={{ backgroundColor: color }}
          aria-hidden="true"
        />
        <span className="truncate">{label}</span>
      </span>
      <span className="shrink-0 font-semibold tabular-nums text-forest-deep">
        {value}
      </span>
    </li>
  );
}

/**
 * What the trip costs so far, for all travellers together. Only prices the
 * backend delivered are added up; what has no price is named, not guessed.
 */
export function CostPanel({ costs, budget }: Props) {
  if (!costs)
    return (
      <section
        className="mt-[15px] shrink-0 rounded-[9px] border border-[#e3e9e7] bg-white px-[11px] pt-[11px] pb-[10px]"
        aria-label="Trip costs"
      >
        <h3 className="m-0 font-ui text-[12px] font-semibold text-[#08252a]">Kosten</h3>
        <p className="mt-1 mb-0 text-[0.78rem] text-muted">
          Costs appear here once the assistant has found a connection.
        </p>
      </section>
    );

  const limit =
    budget && budget.currency === costs.currency
      ? budget.basis === 'per_person'
        ? budget.amount * costs.travelers
        : budget.amount
      : null;
  // The bar is the budget if there is one, otherwise the total.
  const scale = Math.max(limit ?? 0, costs.total, 1);
  const share = (amount: number) => `${(amount / scale) * 100}%`;
  const money = (amount: number) => formatAmount(amount, costs.currency);

  return (
    <section
      className="mt-[15px] shrink-0 rounded-[9px] border border-[#e3e9e7] bg-white px-[11px] pt-[11px] pb-[10px]"
      aria-label="Trip costs"
    >
      <div className="flex items-baseline justify-between gap-3">
        <h3 className="m-0 font-ui text-[12px] font-semibold text-[#08252a]">Kosten</h3>
        {limit !== null && (
          <p className="m-0 text-[0.76rem] text-muted">Budget {money(limit)}</p>
        )}
      </div>
      <div
        className="mt-2.5 flex h-2 overflow-hidden rounded-full bg-mist"
        role="img"
        aria-label={`Flights ${money(costs.flights)}, ways ${money(costs.ways)}`}
      >
        <span style={{ width: share(costs.flights), backgroundColor: FLIGHTS }} />
        <span style={{ width: share(costs.ways), backgroundColor: WAYS }} />
      </div>
      {limit !== null && (
        <p className="mt-1.5 mb-0 text-[0.72rem] text-muted">
          {costs.total <= limit
            ? `${Math.round((costs.total / limit) * 100)} % of the budget planned · ${money(limit - costs.total)} left`
            : `${money(costs.total - limit)} over the budget`}
        </p>
      )}
      <ul className="mt-3 mb-0 flex flex-col gap-1.5 p-0">
        <Row color={FLIGHTS} label="Flights" value={money(costs.flights)} />
        <Row
          color={WAYS}
          label="Ways: to the airport, to the accommodation"
          value={
            costs.ways > 0
              ? `${money(costs.ways)}${costs.unpricedWays ? ' + tickets' : ''}`
              : costs.unpricedWays
                ? 'no fares yet'
                : '–'
          }
        />
        <Row color="#c9cec8" label="Accommodation (later)" value="–" />
      </ul>
      <div className="mt-3 flex items-center justify-between gap-3 rounded-[7px] bg-teal px-4 py-2.5 text-white">
        <span className="text-[0.8rem]">
          Total so far
          {costs.travelers > 1 && ` · ${costs.travelers} travellers`}
        </span>
        <span className="text-[1.15rem] font-bold tabular-nums">
          {money(costs.total)}
        </span>
      </div>
      {(costs.estimated || costs.unpricedWays) && (
        <p className="mt-1.5 mb-0 text-[0.7rem] leading-snug text-muted">
          {costs.estimated && 'Contains estimated prices. '}
          {costs.unpricedWays && 'Tickets for bus and train are not included.'}
        </p>
      )}
    </section>
  );
}
