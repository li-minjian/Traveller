import { Lightbulb, TriangleAlert } from 'lucide-react';
import type { Block, OptionItem } from './messageBlocks';

/**
 * "08:31 Fußweg bis …" or "09:48–10:00 Uhr · Unterkunft → Museum · zu Fuß" →
 * the time set apart from the rest. "Achtung: …" → a warning.
 */
function Detail({ text }: { text: string }) {
  const warning = /^Achtung:\s+(.+)$/.exec(text);
  if (warning)
    return (
      <li className="flex list-none items-start gap-1.5 text-[0.76rem] leading-snug text-[#7a2e1c]">
        <TriangleAlert size={13} className="mt-px shrink-0" aria-hidden="true" />
        <span className="min-w-0">{warning[1]}</span>
      </li>
    );
  const timed = /^(\d{2}:\d{2}(?:–\d{2}:\d{2})?)(?: Uhr)?(?:\s+·)?\s+(.+)$/.exec(text);
  // "Datum: Montag, 07.12.2026" → a row of an info card: the name of the fact, then its value.
  const named = timed ? null : /^([A-Za-zÄÖÜäöüß][A-Za-zÄÖÜäöüß ]{1,15}):\s+(.+)$/.exec(text);
  if (named)
    return (
      <li className="grid list-none grid-cols-[92px_minmax(0,1fr)] gap-x-2 text-[0.78rem] leading-snug">
        <span className="text-muted">{named[1]}</span>
        <span className="min-w-0 font-medium text-forest-deep [overflow-wrap:anywhere]">{named[2]}</span>
      </li>
    );
  return (
    <li className="flex list-none gap-2 text-[0.78rem] leading-snug text-ink">
      {timed ? (
        <>
          <span className="shrink-0 font-semibold tabular-nums text-forest-deep">
            {timed[1]}
          </span>
          <span className="min-w-0">{timed[2]}</span>
        </>
      ) : (
        <span className="min-w-0">{text}</span>
      )}
    </li>
  );
}

function Option({ item }: { item: OptionItem }) {
  return (
    <li className="grid list-none grid-cols-[auto_minmax(0,1fr)] gap-x-2.5 border-t border-line/70 px-3 py-2 first:border-t-0">
      {item.number !== null ? (
        <span className="mt-px grid h-5 w-5 place-items-center rounded-full bg-forest text-[0.66rem] font-bold text-white">
          {item.number}
        </span>
      ) : (
        <span className="mt-px rounded bg-[#fdf3d8] px-1.5 py-0.5 text-[0.66rem] font-bold text-[#7a5600]">
          {item.label}
        </span>
      )}
      <div className="flex min-w-0 flex-col gap-0.5">
        <span className="text-[0.84rem] font-semibold leading-snug tabular-nums text-forest-deep">
          {item.main}
        </span>
        {item.parts.length > 0 && (
          <span className="text-[0.76rem] leading-snug text-muted">
            {item.parts.join(' · ')}
          </span>
        )}
        {item.notes.map((note) => (
          <span
            key={`${note.label}-${note.text}`}
            className={`flex items-start gap-1 text-[0.74rem] leading-snug ${
              note.warning ? 'text-[#7a2e1c]' : 'text-ink'
            }`}
          >
            {note.warning && (
              <TriangleAlert size={13} className="mt-px shrink-0" aria-hidden="true" />
            )}
            <span className="min-w-0">
              {note.label && <strong className="font-semibold">{note.label}: </strong>}
              {note.text}
            </span>
          </span>
        ))}
      </div>
    </li>
  );
}

function BlockView({ block }: { block: Block }) {
  if (block.kind === 'text')
    return <p className="m-0 [overflow-wrap:anywhere]">{block.text}</p>;
  if (block.kind === 'question')
    return (
      <p className="m-0 font-semibold text-forest-deep [overflow-wrap:anywhere]">
        {block.text}
      </p>
    );
  if (block.kind === 'heading')
    return (
      <p className="m-0 mt-1 flex items-center gap-2 text-[0.66rem] font-bold tracking-[0.08em] text-forest uppercase">
        <span className="h-px flex-1 bg-[#cfd8d1]" aria-hidden="true" />
        {block.text}
        <span className="h-px flex-1 bg-[#cfd8d1]" aria-hidden="true" />
      </p>
    );
  if (block.kind === 'tip')
    return (
      <p className="m-0 flex items-start gap-2 rounded-lg border border-[#f0dfa8] bg-[#fff7df] px-3 py-2 text-[0.8rem] leading-snug text-[#5c4300]">
        <Lightbulb size={15} className="mt-0.5 shrink-0" aria-hidden="true" />
        <span className="min-w-0 [overflow-wrap:anywhere]">{block.text}</span>
      </p>
    );
  if (block.kind === 'fact')
    return (
      <div className="rounded-lg border border-line bg-white px-3 py-2">
        <p className="m-0 text-[0.64rem] font-bold tracking-[0.06em] text-muted uppercase">
          {block.label}
        </p>
        <p className="m-0 text-[0.82rem] leading-snug text-forest-deep [overflow-wrap:anywhere]">
          {block.value}
        </p>
        {block.details.length > 0 && (
          <ul className="mt-1.5 mb-0 flex flex-col gap-0.5 border-t border-line/70 p-0 pt-1.5">
            {block.details.map((detail) => (
              <Detail key={detail} text={detail} />
            ))}
          </ul>
        )}
      </div>
    );
  return (
    <div className="rounded-lg border border-line bg-white">
      {block.title && (
        <p className="m-0 border-b border-line/70 px-3 py-1.5 text-[0.74rem] font-bold text-forest-deep">
          {block.title}
        </p>
      )}
      <ol className="m-0 flex flex-col p-0">
        {block.items.map((item) => (
          <Option key={`${item.number}-${item.label}-${item.main}`} item={item} />
        ))}
      </ol>
    </div>
  );
}

/** The blocks of an answer, one below the other. */
export function MessageBody({ blocks }: { blocks: Block[] }) {
  return (
    <>
      {blocks.map((block, index) => (
        // Blocks have no identity of their own and never change order.
        <BlockView key={index} block={block} />
      ))}
    </>
  );
}
