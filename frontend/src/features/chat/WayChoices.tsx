import { Check, ChevronDown, ChevronLeft, ChevronRight, ChevronUp, Lightbulb, Pin, X } from 'lucide-react';
import { useState } from 'react';
import type { WayChoice } from '../../api/client';

type Props = {
  /** The questions nobody answered or closed yet, in the order of the trip. */
  questions: WayChoice[];
  /** One line instead of the whole question: the user is writing about something else. */
  collapsed: boolean;
  onToggle: () => void;
  disabled: boolean;
  /** Another way than the planned one was chosen: `("access", "mode:taxi")`. */
  onAnswer: (kind: WayChoice['kind'], key: string) => void;
  /** The planned way stays; the question is answered without a request. */
  onKeep: (kind: WayChoice['kind']) => void;
  /** All questions are closed without an answer; the plan stays as it is. */
  onDismiss: () => void;
};

/** The answer that is planned for a way: the one the backend marked, else the first. */
function planned(choice: WayChoice): string {
  return (choice.options.find((option) => option.chosen) ?? choice.options[0]).key;
}

/**
 * What tells one question from the same question after the way was planned
 * again: its answers. A closed question comes back when they changed.
 */
export function questionSignature(choice: WayChoice): string {
  return [choice.kind, ...choice.options.map((option) => `${option.key}=${option.label}`)].join('|');
}

/** "Taxi: 03:30–04:00 Uhr · 30 min" → the means of transport set apart from the rest. */
function splitLabel(label: string): { tag: string | null; main: string; parts: string[] } {
  const named = /^([^:·\d][^:·]{1,14}):\s+(.+)$/.exec(label);
  const [main, ...parts] = (named ? named[2] : label).split(' · ');
  return { tag: named ? named[1] : null, main, parts };
}

const iconButton =
  'grid h-7 w-7 shrink-0 place-items-center rounded-md text-forest-deep hover:bg-forest-soft disabled:opacity-40';

/**
 * The open questions about the ways, pinned above the message input: "How do
 * you want to get to the airport?" They stay there while the user writes about
 * something else, so no question is lost; the X closes them without an answer.
 * The planned way is selected already, so answering without a change keeps it.
 */
export function WayChoices({
  questions,
  collapsed,
  onToggle,
  disabled,
  onAnswer,
  onKeep,
  onDismiss,
}: Props) {
  const [index, setIndex] = useState(0);
  /** What is selected per way, where it differs from the plan. */
  const [picked, setPicked] = useState<Record<string, string>>({});
  if (questions.length === 0) return null;
  const position = Math.min(index, questions.length - 1);
  const choice = questions[position];
  const selectedKey = choice.options.some((option) => option.key === picked[choice.kind])
    ? picked[choice.kind]
    : planned(choice);
  const changed = selectedKey !== planned(choice);
  const count = `${questions.length} open ${questions.length === 1 ? 'question' : 'questions'}`;

  const close = (
    <button
      type="button"
      className={iconButton}
      aria-label="Close without answering"
      title="Close without answering: the plan stays as it is"
      onClick={onDismiss}
    >
      <X size={15} aria-hidden="true" />
    </button>
  );

  if (collapsed)
    return (
      <section
        className="mx-3.5 mt-2 flex shrink-0 items-center gap-1 rounded-xl border border-[#b3c1b8] bg-white py-1 pr-1 pl-1.5 shadow-sm"
        aria-label="Open questions"
      >
        <button
          type="button"
          className="flex min-w-0 flex-1 items-center gap-2 rounded-md px-1.5 py-1 text-left hover:bg-forest-soft"
          aria-expanded={false}
          onClick={onToggle}
        >
          <Pin size={13} className="shrink-0 text-forest" aria-hidden="true" />
          <span className="shrink-0 text-[0.74rem] font-bold text-forest-deep">{count}</span>
          <span className="min-w-0 truncate text-[0.76rem] text-muted">{choice.title}</span>
          <ChevronUp size={14} className="ml-auto shrink-0 text-forest-deep" aria-hidden="true" />
        </button>
        {close}
      </section>
    );

  return (
    <section
      className="mx-3.5 mt-2 flex max-h-[52%] min-h-0 shrink-0 flex-col rounded-xl border border-[#b3c1b8] bg-white shadow-[0_-4px_14px_rgb(13_59_44/0.08)]"
      aria-label="Open questions"
    >
      <header className="flex shrink-0 items-center gap-1 border-b border-line/70 py-1 pr-1 pl-3">
        <Pin size={13} className="shrink-0 text-forest" aria-hidden="true" />
        <span className="mr-auto text-[0.64rem] font-bold tracking-[0.06em] text-muted uppercase">
          Open question {position + 1} of {questions.length}
        </span>
        {questions.length > 1 && (
          <>
            <button
              type="button"
              className={iconButton}
              aria-label="Previous question"
              disabled={position === 0}
              onClick={() => setIndex(position - 1)}
            >
              <ChevronLeft size={15} aria-hidden="true" />
            </button>
            <button
              type="button"
              className={iconButton}
              aria-label="Next question"
              disabled={position === questions.length - 1}
              onClick={() => setIndex(position + 1)}
            >
              <ChevronRight size={15} aria-hidden="true" />
            </button>
          </>
        )}
        <button
          type="button"
          className={iconButton}
          aria-label="Minimise the question"
          title="Minimise: the question stays pinned"
          aria-expanded
          onClick={onToggle}
        >
          <ChevronDown size={15} aria-hidden="true" />
        </button>
        {close}
      </header>
      <fieldset className="m-0 min-h-0 overflow-y-auto border-0 p-0 [scrollbar-width:thin]" disabled={disabled}>
        <legend className="px-3 pt-2.5 pb-1.5 text-[0.86rem] font-bold leading-snug text-forest-deep">
          {choice.title}
        </legend>
        <ul className="m-0 flex flex-col p-0">
          {choice.options.map((option) => {
            const selected = selectedKey === option.key;
            const { tag, main, parts } = splitLabel(option.label);
            return (
              <li key={option.key} className="list-none border-t border-line/70">
                <label
                  className={`grid cursor-pointer grid-cols-[auto_minmax(0,1fr)_auto] items-start gap-x-2.5 px-3 py-2 ${
                    selected ? 'bg-forest-soft' : 'hover:bg-[#fafbf8]'
                  }`}
                >
                  <input
                    type="radio"
                    className="mt-1 accent-[#0d3b2c]"
                    name={`way-${choice.kind}`}
                    value={option.key}
                    checked={selected}
                    onChange={() =>
                      setPicked((current) => ({ ...current, [choice.kind]: option.key }))
                    }
                  />
                  <span className="flex min-w-0 flex-col gap-0.5">
                    <span className="text-[0.84rem] font-semibold leading-snug tabular-nums text-forest-deep">
                      {tag && (
                        <span className="mr-1.5 rounded bg-[#fdf3d8] px-1.5 py-0.5 text-[0.66rem] font-bold text-[#7a5600]">
                          {tag}
                        </span>
                      )}
                      {main}
                    </span>
                    {parts.length > 0 && (
                      <span className="text-[0.76rem] leading-snug text-muted">
                        {parts.join(' · ')}
                      </span>
                    )}
                  </span>
                  {option.chosen && (
                    <span className="mt-0.5 rounded bg-[#e6f2ea] px-1.5 py-0.5 text-[0.64rem] font-semibold text-[#1f7a4d]">
                      Planned
                    </span>
                  )}
                </label>
              </li>
            );
          })}
        </ul>
        {choice.advice && (
          <p className="m-0 flex items-start gap-2 border-t border-[#f0dfa8] bg-[#fff7df] px-3 py-2 text-[0.78rem] leading-snug text-[#5c4300]">
            <Lightbulb size={14} className="mt-0.5 shrink-0" aria-hidden="true" />
            <span className="min-w-0">{choice.advice}</span>
          </p>
        )}
        <footer className="flex items-center justify-between gap-2 border-t border-line/70 px-3 py-2">
          <span className="min-w-0 text-[0.7rem] leading-snug text-muted">
            {changed ? 'The plan changes with your answer.' : 'You can also just keep writing.'}
          </span>
          <button
            type="button"
            className="inline-flex shrink-0 items-center gap-1 rounded-full bg-forest px-3 py-1 text-[0.74rem] font-semibold text-white hover:bg-forest-deep"
            onClick={() => {
              if (changed) onAnswer(choice.kind, selectedKey);
              else onKeep(choice.kind);
            }}
          >
            <Check size={13} aria-hidden="true" /> {changed ? 'Use this way' : 'Keep as planned'}
          </button>
        </footer>
      </fieldset>
    </section>
  );
}
