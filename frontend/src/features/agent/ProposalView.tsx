import {
  BedDouble,
  CarTaxiFront,
  Footprints,
  Info,
  MapPin,
  Plane,
  SearchX,
  TramFront,
  TriangleAlert,
} from 'lucide-react';
import type { ReactNode } from 'react';
import type { AgentPlace, AgentProposal, AgentSection } from '../../api/client';
import { money, price, seconds, timeRange, tokens } from './format';

const MODE_ICONS: Record<string, typeof Plane> = {
  flight: Plane,
  transit: TramFront,
  taxi: CarTaxiFront,
  walk: Footprints,
};

/** A proposal of the agentic mode. Every price and time comes from a tool result. */
export function ProposalView({ proposal }: { proposal: AgentProposal }) {
  const { flags } = proposal;
  const parts = [...proposal.sections, ...proposal.ways];
  const usedTokens = proposal.run ? tokens(proposal.run.input_tokens, proposal.run.output_tokens) : null;
  return (
    <article className="grid gap-4" aria-label={`Vorschlag: ${proposal.title}`}>
      <header className="grid gap-1.5">
        <h3 className="m-0 font-display text-[24px] leading-tight font-semibold tracking-[-0.02em] text-ink">
          {proposal.title}
        </h3>
        <p className="m-0 text-[13px] leading-relaxed text-[#203b35]">{proposal.summary}</p>
        <p className="m-0 text-[11px] text-muted">
          {proposal.summary_source === 'model'
            ? 'Zusammenfassung des Agenten, nur in Worten: Preise und Zeiten stehen unten, aus den Tool-Ergebnissen.'
            : 'Zusammenfassung vom System: Die des Agenten fehlte, enthielt Zahlen oder eine ungeprüfte Budget-Aussage.'}
        </p>
      </header>

      <p
        className="m-0 flex items-center gap-2 rounded-md border border-forest-line bg-forest-soft px-3 py-2 text-[12px] font-semibold text-forest-deep"
        data-testid="booking-note"
      >
        <Info size={14} className="shrink-0 text-forest" aria-hidden="true" />
        {proposal.booking}
      </p>

      {parts.length > 0 && (
        <ol className="m-0 grid list-none gap-2 p-0" aria-label="Ablauf">
          {parts.map((part, index) => (
            <SectionItem key={`${part.kind}-${index}`} section={part} />
          ))}
        </ol>
      )}

      {proposal.places.length > 0 && (
        <ul className="m-0 grid list-none gap-2 p-0" aria-label="Orte">
          {proposal.places.map((place) => (
            <li key={place.id}>
              <PlaceCard place={place} />
            </li>
          ))}
        </ul>
      )}

      {(proposal.costs || proposal.budget) && <Costs proposal={proposal} />}

      <div className="grid gap-2">
        <FlagList title="Fehlt" items={flags.missing} tone="warn" icon={<TriangleAlert size={13} />} />
        <FlagList
          title="Nicht erreichbar"
          items={flags.unavailable}
          tone="warn"
          icon={<TriangleAlert size={13} />}
        />
        <FlagList title="Nichts gefunden" items={flags.not_found} tone="plain" icon={<SearchX size={13} />} />
        <FlagList title="Geschätzt" items={flags.estimates} tone="estimate" />
        <FlagList title="Demo-Daten" items={flags.demo_data} tone="demo" />
        <FlagList title="Nicht geplant (ohne Unterkunft)" items={flags.not_planned} tone="plain" />
        <FlagList title="Offen" items={proposal.open_points} tone="plain" />
      </div>

      {proposal.run && (
        <p className="m-0 text-[10.5px] text-muted" data-testid="run-summary">
          {proposal.run.model_calls} Modellaufrufe · {proposal.run.tool_calls} Toolaufrufe ·{' '}
          {proposal.run.specialist_calls} Spezialagenten · {seconds(proposal.run.duration_ms)}
          {usedTokens && ` · ${usedTokens}`}
          {proposal.run.stops.length > 0 && ` · Grenzen: ${proposal.run.stops.join(', ')}`}
        </p>
      )}
    </article>
  );
}

function SectionItem({ section }: { section: AgentSection }) {
  const Icon = section.kind === 'stay' ? BedDouble : (MODE_ICONS[section.mode ?? ''] ?? MapPin);
  const when = timeRange(section.departure, section.arrival);
  return (
    <li className="grid grid-cols-[28px_1fr_auto] items-start gap-x-2.5 rounded-lg border border-line bg-white px-3 py-2.5">
      <span className="mt-0.5 grid h-7 w-7 place-items-center rounded-full bg-tint text-forest" aria-hidden="true">
        <Icon size={14} />
      </span>
      <div className="grid min-w-0 gap-0.5">
        <span className="text-[10px] font-bold tracking-[0.06em] text-muted uppercase">{section.label}</span>
        {when && <span className="text-[12.5px] font-semibold text-ink">{when}</span>}
        {section.detail && <span className="text-[12px] text-[#3b524c]">{section.detail}</span>}
        {section.place?.website && (
          <a
            href={section.place.website}
            target="_blank"
            rel="noreferrer"
            className="text-[11.5px] text-forest underline-offset-2 hover:underline"
          >
            Website
          </a>
        )}
        <span className="mt-0.5 flex flex-wrap gap-1">
          {section.is_estimate && <Badge tone="estimate">geschätzt</Badge>}
          {section.demo_data && <Badge tone="demo">Demo-Daten</Badge>}
        </span>
      </div>
      <span
        className={`text-right text-[12.5px] font-semibold whitespace-nowrap ${
          section.price ? 'text-ink' : 'text-muted'
        }`}
      >
        {price(section.price)}
      </span>
    </li>
  );
}

function PlaceCard({ place }: { place: AgentPlace }) {
  return (
    <div className="grid gap-0.5 rounded-lg border border-line bg-white px-3 py-2.5">
      <span className="text-[13px] font-semibold text-ink">{place.name}</span>
      {place.address && <span className="text-[12px] text-[#3b524c]">{place.address}</span>}
      <span className="flex flex-wrap items-center gap-1.5 text-[11px] text-muted">
        {place.stars ? <span>{place.stars} Sterne</span> : null}
        {place.distance_m !== null && <span>{Math.round(place.distance_m)} m entfernt</span>}
        {place.website && (
          <a href={place.website} target="_blank" rel="noreferrer" className="text-forest hover:underline">
            Website
          </a>
        )}
        {place.demo_data && <Badge tone="demo">Demo-Daten</Badge>}
      </span>
    </div>
  );
}

function Costs({ proposal }: { proposal: AgentProposal }) {
  const { costs, budget } = proposal;
  const status = {
    within: 'eingehalten',
    over: 'überschritten',
    unknown: 'noch nicht sicher – es fehlen Preise',
  } as const;
  return (
    <div className="grid gap-1 rounded-lg border border-line bg-white px-3 py-2.5 text-[12px] text-[#203b35]">
      {costs && (
        <p className="m-0">
          <span className="font-semibold text-ink">Bekannte Kosten: {money(costs.known_total, costs.currency)}</span>
          {costs.estimated_share > 0 && ` (davon geschätzt ${money(costs.estimated_share, costs.currency)})`}
        </p>
      )}
      {costs && costs.unpriced.length > 0 && <p className="m-0 text-muted">Ohne Preis: {costs.unpriced.join(', ')}</p>}
      {budget && (
        <p
          className={`m-0 font-semibold ${budget.status === 'over' ? 'text-[#b42318]' : 'text-forest-deep'}`}
          data-testid="budget"
        >
          Budget {money(budget.limit, budget.currency)}: {status[budget.status]}
        </p>
      )}
    </div>
  );
}

type Tone = 'warn' | 'estimate' | 'demo' | 'plain';

const TONES: Record<Tone, string> = {
  warn: 'border-[#f3d3a4] bg-[#fff8ec] text-[#7a4a06]',
  estimate: 'border-[#e8dcb0] bg-[#fffbea] text-[#6b5306]',
  demo: 'border-[#ddd6f3] bg-[#f6f3ff] text-[#4b3b8f]',
  plain: 'border-line bg-white text-[#203b35]',
};

function FlagList({ title, items, tone, icon }: { title: string; items: string[]; tone: Tone; icon?: ReactNode }) {
  if (items.length === 0) return null;
  return (
    <section className={`rounded-md border px-3 py-2 text-[12px] ${TONES[tone]}`} aria-label={title}>
      <h4 className="m-0 flex items-center gap-1.5 font-sans text-[11px] font-bold tracking-[0.04em] uppercase">
        {icon}
        {title}
      </h4>
      <ul className="m-0 mt-1 grid gap-0.5 pl-4">
        {items.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
    </section>
  );
}

function Badge({ tone, children }: { tone: Tone; children: ReactNode }) {
  return (
    <span className={`rounded-full border px-1.5 py-px text-[10px] font-semibold ${TONES[tone]}`}>{children}</span>
  );
}
