import { Check, ChevronLeft, ChevronRight, Lightbulb } from 'lucide-react';
import { useState } from 'react';
import type { WayChoice } from '../../api/client';

type Props = {
  /** One question per way the planner offers several answers for. */
  choices: WayChoice[];
  disabled: boolean;
  /** The ways whose answer differs from what is planned: `{access: "option:2"}`. */
  onConfirm: (changed: Record<string, string>) => void;
};

/** The answer that is planned for a way: the one the backend marked, else the first. */
function planned(choice: WayChoice): string {
  return (choice.options.find((option) => option.chosen) ?? choice.options[0]).key;
}

/** "Taxi: 03:30–04:00 Uhr · 30 min" → the means of transport set apart from the rest. */
function splitLabel(label: string): { tag: string | null; main: string; parts: string[] } {
  const named = /^([^:·\d][^:·]{1,14}):\s+(.+)$/.exec(label);
  const [main, ...parts] = (named ? named[2] : label).split(' · ');
  return { tag: named ? named[1] : null, main, parts };
}

/**
 * The ways to choose from as questions with answers to click, one question
 * at a time: "How do you want to get to the airport?" The answer the planner
 * planned is selected already, so confirming without a change keeps the plan.
 */
export function WayChoices({ choices, disabled, onConfirm }: Props) {
  const [step, setStep] = useState(0);
  const [answers, setAnswers] = useState<Record<string, string>>(() =>
    Object.fromEntries(choices.map((choice) => [choice.kind, planned(choice)])),
  );
  const [kept, setKept] = useState(false);
  const choice = choices[Math.min(step, choices.length - 1)];
  const last = step >= choices.length - 1;

  function confirm() {
    const changed = Object.fromEntries(
      choices
        .filter((item) => answers[item.kind] !== planned(item))
        .map((item) => [item.kind, answers[item.kind]]),
    );
    if (Object.keys(changed).length === 0) setKept(true);
    else onConfirm(changed);
  }

  if (kept)
    return (
      <section className="rounded-lg border border-line bg-white" aria-label="Your ways">
        <p className="m-0 flex items-center gap-1.5 border-b border-line/70 px-3 py-1.5 text-[0.74rem] font-bold text-forest-deep">
          <Check size={13} aria-hidden="true" /> Kept as planned
        </p>
        <ul className="m-0 flex flex-col p-0">
          {choices.map((item) => {
            const option = item.options.find((candidate) => candidate.key === planned(item));
            return (
              <li key={item.kind} className="list-none px-3 py-1.5 not-first:border-t not-first:border-line/70">
                <span className="block text-[0.72rem] leading-snug text-muted">{item.title}</span>
                <span className="block text-[0.8rem] leading-snug text-forest-deep tabular-nums">
                  {option?.label}
                </span>
              </li>
            );
          })}
        </ul>
        <p className="m-0 border-t border-line/70 px-3 py-1.5 text-[0.72rem] leading-snug text-muted">
          You can still change a way by telling the assistant.
        </p>
      </section>
    );

  return (
    <section
      className="rounded-lg border border-[#b3c1b8] bg-white"
      aria-label="Choose your ways"
    >
      <header className="flex items-center justify-between gap-2 border-b border-line/70 px-3 py-1.5">
        <span className="text-[0.64rem] font-bold tracking-[0.06em] text-muted uppercase">
          Question {step + 1} of {choices.length}
        </span>
        <span className="flex gap-1" aria-hidden="true">
          {choices.map((item, index) => (
            <span
              key={item.kind}
              className={`h-1.5 w-5 rounded-full ${index <= step ? 'bg-forest' : 'bg-line'}`}
            />
          ))}
        </span>
      </header>
      <fieldset className="m-0 border-0 p-0" disabled={disabled}>
        <legend className="px-3 pt-2.5 pb-1.5 text-[0.86rem] font-bold leading-snug text-forest-deep">
          {choice.title}
        </legend>
        <ul className="m-0 flex flex-col p-0">
          {choice.options.map((option) => {
            const selected = answers[choice.kind] === option.key;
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
                      setAnswers((current) => ({ ...current, [choice.kind]: option.key }))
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
          <button
            type="button"
            className="inline-flex items-center gap-1 rounded-full px-2 py-1 text-[0.74rem] font-semibold text-forest-deep hover:bg-forest-soft disabled:invisible"
            disabled={step === 0}
            onClick={() => setStep((current) => current - 1)}
          >
            <ChevronLeft size={13} aria-hidden="true" /> Back
          </button>
          {last ? (
            <button
              type="button"
              className="inline-flex items-center gap-1 rounded-full bg-forest px-3 py-1 text-[0.74rem] font-semibold text-white hover:bg-forest-deep"
              onClick={confirm}
            >
              <Check size={13} aria-hidden="true" /> Confirm
            </button>
          ) : (
            <button
              type="button"
              className="inline-flex items-center gap-1 rounded-full bg-forest px-3 py-1 text-[0.74rem] font-semibold text-white hover:bg-forest-deep"
              onClick={() => setStep((current) => current + 1)}
            >
              Next <ChevronRight size={13} aria-hidden="true" />
            </button>
          )}
        </footer>
      </fieldset>
    </section>
  );
}
