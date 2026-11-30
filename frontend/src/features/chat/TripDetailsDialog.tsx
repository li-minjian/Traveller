import { Check, RefreshCw, X } from 'lucide-react';
import { useEffect, useId, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import type { TripFieldsInput, TripState } from '../../api/client';

type DetailsForm = {
  departure: string;
  return: string;
  travelers: string;
  budget: string;
  oneWay: boolean;
};

const emptyDetails: DetailsForm = {
  departure: '',
  return: '',
  travelers: '',
  budget: '',
  oneWay: false,
};

function detailsFromState(state: TripState): DetailsForm {
  return {
    departure: state.departure.value?.earliest ?? '',
    return: state.return.value?.earliest ?? '',
    travelers: state.travelers.value?.toString() ?? '',
    budget: state.budget.value?.amount.toString() ?? '',
    oneWay: state.trip_type.value === 'one_way',
  };
}

/**
 * Modal form for the structured trip fields that can be edited without chat
 * text. Only changed values are sent through the message endpoint as `fields`;
 * the agent's reply and the returned trip state then update the workspace.
 */
export function TripDetailsDialog({
  open,
  state,
  busy,
  error,
  onClose,
  onSubmit,
}: {
  open: boolean;
  state: TripState;
  busy: boolean;
  error: string | null;
  onClose: () => void;
  onSubmit: (fields: TripFieldsInput) => void;
}) {
  const titleId = useId();
  const errorId = useId();
  const firstInput = useRef<HTMLInputElement>(null);
  const [form, setForm] = useState<DetailsForm>(emptyDetails);
  const [localError, setLocalError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setForm(detailsFromState(state));
    setLocalError(null);
    const frame = requestAnimationFrame(() => firstInput.current?.focus());
    return () => cancelAnimationFrame(frame);
  }, [open, state]);

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  if (!open) return null;

  const budgetBasis = state.budget.value?.basis ?? 'trip_total';
  const budgetLabel =
    budgetBasis === 'per_person'
      ? 'Budget per person (EUR)'
      : 'Budget total (EUR)';
  const budgetCurrency = state.budget.value?.currency ?? 'EUR';
  const shownError = localError ?? error;

  function submit(event: FormEvent) {
    event.preventDefault();
    const current = detailsFromState(state);
    const fields: TripFieldsInput = {};

    if (form.departure !== current.departure)
      fields.departure = form.departure || null;

    if (form.oneWay !== current.oneWay)
      fields.trip_type = form.oneWay ? 'one_way' : 'round_trip';

    if (form.oneWay) {
      if (current.return) fields.return = null;
    } else if (form.return !== current.return) {
      fields.return = form.return || null;
    }

    if (form.travelers !== current.travelers) {
      const travelers = Number(form.travelers);
      if (
        form.travelers.trim() &&
        !(Number.isInteger(travelers) && travelers >= 1)
      ) {
        setLocalError('Enter at least one traveller.');
        return;
      }
      fields.travelers = form.travelers.trim() ? travelers : null;
    }

    if (form.budget !== current.budget) {
      const amount = Number(form.budget);
      if (form.budget.trim() && !(Number.isFinite(amount) && amount >= 0)) {
        setLocalError('Enter a valid budget.');
        return;
      }
      fields.budget = form.budget.trim()
        ? {
            amount,
            currency: budgetCurrency,
            basis: budgetBasis,
          }
        : null;
    }

    setLocalError(null);
    onSubmit(fields);
  }

  return (
    <div
      className="fixed inset-0 z-[100] grid place-items-center bg-[#00151a]/35 p-4 backdrop-blur-[2px]"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={shownError ? errorId : undefined}
        className="w-full max-w-[440px] rounded-xl border border-line bg-white p-6 shadow-[0_24px_70px_rgb(0_21_26/0.22)] max-[480px]:p-5"
      >
        <div className="flex items-start justify-between gap-4">
          <div>
            <p className="font-mono text-[9px] font-bold tracking-[0.16em] text-[#4f9a93] uppercase">
              Trip preferences
            </p>
            <h2
              id={titleId}
              className="mt-1 font-display text-[1.7rem] leading-none font-semibold text-ink"
            >
              Dates &amp; travelers
            </h2>
          </div>
          <button
            type="button"
            className="grid h-8 w-8 shrink-0 place-items-center rounded-full text-[#6c807a] transition hover:bg-tint hover:text-ink"
            onClick={onClose}
            aria-label="Close trip details"
          >
            <X size={17} />
          </button>
        </div>

        <form className="mt-5 grid gap-4" onSubmit={submit}>
          <div className="grid grid-cols-2 gap-3 max-[420px]:grid-cols-1">
            <label className="grid gap-1.5 text-[10.5px] font-semibold text-[#536862]">
              Departure
              <input
                ref={firstInput}
                type="date"
                value={form.departure}
                onChange={(event) =>
                  setForm((current) => ({
                    ...current,
                    departure: event.target.value,
                  }))
                }
                disabled={busy}
                className="h-9 min-w-0 rounded-md border border-line bg-white px-2.5 text-[12px] font-medium text-ink outline-none focus:border-teal focus:ring-2 focus:ring-teal/10 disabled:bg-mist disabled:opacity-60"
              />
            </label>
            <label className="grid gap-1.5 text-[10.5px] font-semibold text-[#536862]">
              Return
              <input
                type="date"
                value={form.oneWay ? '' : form.return}
                onChange={(event) =>
                  setForm((current) => ({
                    ...current,
                    return: event.target.value,
                  }))
                }
                disabled={busy || form.oneWay}
                className="h-9 min-w-0 rounded-md border border-line bg-white px-2.5 text-[12px] font-medium text-ink outline-none focus:border-teal focus:ring-2 focus:ring-teal/10 disabled:bg-mist disabled:opacity-60"
              />
            </label>
          </div>

          <div className="grid grid-cols-2 gap-3 max-[420px]:grid-cols-1">
            <label className="grid gap-1.5 text-[10.5px] font-semibold text-[#536862]">
              Travelers
              <input
                type="number"
                min={1}
                inputMode="numeric"
                value={form.travelers}
                onChange={(event) =>
                  setForm((current) => ({
                    ...current,
                    travelers: event.target.value,
                  }))
                }
                disabled={busy}
                className="h-9 min-w-0 rounded-md border border-line bg-white px-2.5 text-[12px] font-medium text-ink outline-none focus:border-teal focus:ring-2 focus:ring-teal/10 disabled:bg-mist disabled:opacity-60"
              />
            </label>
            <label className="grid gap-1.5 text-[10.5px] font-semibold text-[#536862]">
              {budgetLabel}
              <input
                type="number"
                min={0}
                step="0.01"
                inputMode="decimal"
                value={form.budget}
                onChange={(event) =>
                  setForm((current) => ({
                    ...current,
                    budget: event.target.value,
                  }))
                }
                disabled={busy}
                className="h-9 min-w-0 rounded-md border border-line bg-white px-2.5 text-[12px] font-medium text-ink outline-none focus:border-teal focus:ring-2 focus:ring-teal/10 disabled:bg-mist disabled:opacity-60"
              />
            </label>
          </div>

          <label className="inline-flex w-fit items-center gap-2 text-[11.5px] font-medium text-[#425852]">
            <input
              type="checkbox"
              checked={form.oneWay}
              onChange={(event) =>
                setForm((current) => ({
                  ...current,
                  oneWay: event.target.checked,
                }))
              }
              disabled={busy}
              className="size-3.5 accent-teal"
            />
            One-way trip
          </label>

          {shownError && (
            <p
              id={errorId}
              className="rounded-md border border-[#e7c4ba] bg-[#fdf4f1] px-3 py-2 text-[11px] leading-snug text-[#7a2e1c]"
              role="alert"
            >
              {shownError}
            </p>
          )}

          <div className="mt-1 flex items-center justify-end gap-2">
            <button
              type="button"
              className="h-9 rounded-full px-3.5 text-[11.5px] font-semibold text-[#536862] transition hover:bg-mist"
              onClick={onClose}
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={busy}
              className="inline-flex h-9 items-center gap-1.5 rounded-full bg-ink px-4 text-[11.5px] font-semibold text-white transition hover:bg-[#0b2b33] active:translate-y-px active:bg-[#071e24] disabled:opacity-60"
            >
              {busy ? (
                <>
                  <RefreshCw size={13} className="animate-spin" /> Updating…
                </>
              ) : (
                <>
                  <Check size={13} /> Update trip
                </>
              )}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
