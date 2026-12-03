import type { Money } from '../../api/client';
import { formatAmount, formatBudgetAmount } from './format';
import type { TripCosts } from './route';

type Props = {
  costs: TripCosts | null;
  /** The budget from the trip state, if the user named one. */
  budget: Money | null;
};

const FLIGHTS = '#7890b0';
const WAYS = '#e8e830';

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
    <li className="flex list-none items-center justify-between gap-3 py-[5px] font-ui text-[10.5px]">
      <span className="flex min-w-0 items-center gap-2 text-[#425852]">
        <span
          className="h-2.5 w-2.5 shrink-0 rounded-full"
          style={{ backgroundColor: color }}
          aria-hidden="true"
        />
        <span className="truncate">{label}</span>
      </span>
      <span className="shrink-0 font-ui text-[10px] font-semibold text-[#263d37]">
        {value}
      </span>
    </li>
  );
}

/**
 * The Penpot "Kosten" card: budget bar, the cost rows and the Gesamt button.
 * Only prices the backend delivered are added up; what has no price is named,
 * not guessed.
 */
export function CostPanel({ costs, budget }: Props) {
  if (!costs) {
    return (
      <section
        className="mt-[15px] shrink-0 rounded-[9px] border border-[#e3e9e7] bg-white px-[11px] pt-[11px] pb-[10px]"
        aria-label="Trip costs"
      >
        <h3 className="m-0 font-ui text-[12px] font-semibold text-[#08252a]">
          Kosten
        </h3>
        <p className="mt-1 mb-0 font-ui text-[10px] leading-snug text-muted">
          Kosten erscheinen hier, sobald der Assistent eine Verbindung gefunden
          hat.
        </p>
      </section>
    );
  }

  const limit =
    budget && budget.currency === costs.currency
      ? budget.basis === 'per_person'
        ? budget.amount * costs.travelers
        : budget.amount
      : null;
  const money = (amount: number) => formatAmount(amount, costs.currency);
  const usedPercent = limit
    ? Math.round((costs.total / limit) * 100)
    : null;
  const free = limit !== null ? limit - costs.total : null;
  // Past the budget the bar shows the costs as they are and hatches the part
  // beyond the limit, as in the Penpot over-budget variant. The position where
  // the limit falls is the left edge of that striped section.
  const budgetCut =
    limit !== null && costs.total > limit ? (limit / costs.total) * 100 : null;
  const scale =
    budgetCut !== null ? costs.total : Math.max(limit ?? costs.total, 1);
  const status =
    usedPercent === null || free === null
      ? 'Kein Budget angegeben'
      : free >= 0
        ? `${usedPercent}% des Budgets verplant · ${money(free)} frei`
        : `${usedPercent}% des Budgets verplant · ${money(-free)} über Budget`;

  return (
    <section
      className="mt-[15px] shrink-0 rounded-[9px] border border-[#e3e9e7] bg-white px-[11px] pt-[11px] pb-[10px]"
      aria-label="Trip costs"
    >
      <div className="flex items-baseline justify-between gap-3">
        <h3 className="m-0 font-ui text-[12px] font-semibold text-[#08252a]">
          Kosten
        </h3>
        <p className="m-0 font-ui text-[9px] font-medium text-[#697579]">
          Budget {limit !== null ? formatBudgetAmount(limit, costs.currency) : '–'}
        </p>
      </div>

      <div
        className="relative mt-2.5 flex h-2 overflow-hidden rounded-full bg-[#e8e8e8]"
        role="img"
        aria-label={`Flüge ${money(costs.flights)}, Wege ${money(costs.ways)}${
          budgetCut !== null ? ', Budget überschritten' : ''
        }`}
      >
        <span
          className="h-full"
          style={{
            width: `${(costs.flights / scale) * 100}%`,
            backgroundColor: FLIGHTS,
          }}
        />
        <span
          className="h-full"
          style={{
            width: `${(costs.ways / scale) * 100}%`,
            backgroundColor: WAYS,
          }}
        />
        {budgetCut !== null && (
          <span
            data-testid="budget-overflow"
            className="pointer-events-none absolute inset-y-0 right-0 rounded-r-full"
            style={{
              left: `${budgetCut}%`,
              // The part beyond the budget is greyed out; the red stripes lie
              // on top at the 20° angle of the Penpot pattern. A thin wash
              // keeps the cost colours faintly visible underneath.
              backgroundColor: 'rgba(237, 239, 239, 0.45)',
              backgroundImage:
                'repeating-linear-gradient(70deg, #c14a4a 0 1px, transparent 1px 5px)',
            }}
            aria-hidden="true"
          />
        )}
      </div>

      <p className="mt-1.5 mb-0 font-ui text-[9px] text-[#93a39e]">
        {status}
      </p>

      <ul className="mt-1.5 divide-y divide-[#f0f3f1] p-0">
        <Row color={FLIGHTS} label="Flüge" value={money(costs.flights)} />
        <Row
          color={WAYS}
          label="Wege"
          value={
            costs.ways > 0
              ? `${money(costs.ways)}${costs.unpricedWays ? ' + Tickets' : ''}`
              : costs.unpricedWays
                ? 'ohne Preis'
                : '–'
          }
        />
        <Row color="#489858" label="Unterkunft" value="–" />
      </ul>

      <button
        type="button"
        className={`mt-3 flex h-[30px] w-full items-center justify-between rounded-[7px] pr-[15px] pl-2.5 text-white transition duration-150 ${
          budgetCut !== null
            ? 'bg-[#7e0820] hover:bg-[#8f0d26] active:bg-[#650617]'
            : 'bg-teal hover:bg-[#0a938b] active:bg-[#066d68]'
        }`}
        aria-label={`Gesamt ${money(costs.total)} – continue to the next step`}
        title="Continue to the next step"
      >
        <span className="font-ui text-[11px] font-semibold">Gesamt</span>
        <span className="font-ui text-[11px] font-semibold">
          {money(costs.total)}
        </span>
      </button>

      {(costs.estimated || costs.unpricedWays) && (
        <p className="mt-1.5 mb-0 font-ui text-[9px] leading-snug text-muted">
          {costs.estimated && 'Enthält geschätzte Preise. '}
          {costs.unpricedWays && 'Tickets für Bus und Bahn sind nicht enthalten.'}
        </p>
      )}
    </section>
  );
}
