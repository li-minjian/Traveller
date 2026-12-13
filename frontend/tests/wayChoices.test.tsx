// @vitest-environment jsdom
/// <reference types="vitest/jsdom" />
import { cleanup, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { WayChoice } from '../src/api/client';
import { WayChoices, questionSignature } from '../src/features/chat/WayChoices';
import { aroundChoices, parseMessage } from '../src/features/chat/messageBlocks';

afterEach(cleanup);

// As the backend sends them with a reply (backend/agent/door_to_door.py, `choices_for`).
const toAirport: WayChoice = {
  kind: 'access',
  title: 'Wie möchtest du zum Flughafen kommen?',
  advice: 'Ehrlich gesagt würde ich hier ein Taxi nehmen: die Fahrt liegt mitten in der Nacht.',
  options: [
    { key: 'option:1', mode: 'transit', label: '03:15–04:00 Uhr · 45 min · ohne Umstieg · S9', chosen: true },
    { key: 'option:2', mode: 'transit', label: '03:00–04:00 Uhr · 1 h 00 min · 1 Umstieg · M4, RE8', chosen: false },
    { key: 'mode:taxi', mode: 'taxi', label: 'Taxi: 03:30–04:00 Uhr · 30 min · etwa 61,00 € insgesamt (geschätzt)', chosen: false },
  ],
};
const backHome: WayChoice = {
  kind: 'return_egress',
  title: 'Wie möchtest du am 27.05. vom Flughafen nach Hause kommen?',
  advice: null,
  options: [
    { key: 'option:1', mode: 'transit', label: '16:05–16:50 Uhr · 45 min · ohne Umstieg · S9', chosen: true },
    { key: 'mode:taxi', mode: 'taxi', label: 'Taxi: 16:05–16:35 Uhr · 30 min · etwa 61,00 € insgesamt (geschätzt)', chosen: false },
  ],
};
const toHotel: WayChoice = {
  kind: 'egress',
  title: 'Wie möchtest du vom Flughafen zur Unterkunft kommen?',
  advice: null,
  options: [
    { key: 'mode:walk', mode: 'walk', label: 'Zu Fuß: 13:50–13:58 Uhr · 8 min', chosen: true },
    { key: 'mode:taxi', mode: 'taxi', label: 'Taxi: 13:50–14:00 Uhr · 10 min · etwa 6,00 € insgesamt (geschätzt)', chosen: false },
  ],
};

/** The pinned questions with spies for everything they can do. */
function pin(questions: WayChoice[], props: { collapsed?: boolean; disabled?: boolean } = {}) {
  const spies = { onAnswer: vi.fn(), onKeep: vi.fn(), onDismiss: vi.fn(), onToggle: vi.fn() };
  const view = render(
    <WayChoices
      questions={questions}
      collapsed={props.collapsed ?? false}
      disabled={props.disabled ?? false}
      {...spies}
    />,
  );
  return { ...spies, view, user: userEvent.setup() };
}

describe('WayChoices', () => {
  it('asks one question at a time and sends the answer that differs from the plan', async () => {
    const { onAnswer, onKeep, user } = pin([toAirport, backHome]);

    // Question 1: the planned way is selected already, the advice belongs to this question.
    expect(screen.getByText('Open question 1 of 2')).toBeTruthy();
    expect(screen.getByText(toAirport.title)).toBeTruthy();
    expect(screen.getAllByRole('radio')).toHaveLength(3);
    expect((screen.getAllByRole('radio')[0] as HTMLInputElement).checked).toBe(true);
    expect(screen.getByText('Planned')).toBeTruthy();
    expect(screen.getByText(/mitten in der Nacht/)).toBeTruthy();
    // The means of transport is set apart from the times.
    expect(screen.getByText('Taxi')).toBeTruthy();
    expect(screen.getByText('03:30–04:00 Uhr')).toBeTruthy();
    // Nothing changed yet: the button keeps the plan.
    expect(screen.getByRole('button', { name: /Keep as planned/ })).toBeTruthy();

    await user.click(screen.getByRole('radio', { name: /Taxi/ }));
    // The other question can be looked at first; the selection stays.
    await user.click(screen.getByRole('button', { name: 'Next question' }));
    expect(screen.getByText('Open question 2 of 2')).toBeTruthy();
    expect(screen.getByText(backHome.title)).toBeTruthy();
    expect(screen.queryByText(/mitten in der Nacht/)).toBeNull();
    expect(screen.getAllByRole('radio')).toHaveLength(2);
    await user.click(screen.getByRole('button', { name: 'Previous question' }));
    expect((screen.getByRole('radio', { name: /Taxi/ }) as HTMLInputElement).checked).toBe(true);

    await user.click(screen.getByRole('button', { name: /Use this way/ }));
    expect(onAnswer).toHaveBeenCalledExactlyOnceWith('access', 'mode:taxi');
    expect(onKeep).not.toHaveBeenCalled();
  });

  it('keeps the plan without a request when nothing was changed', async () => {
    const { onAnswer, onKeep, user } = pin([toHotel]);
    // A single question has no arrows; the walk is what is planned.
    expect(screen.getByText('Open question 1 of 1')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Next question' })).toBeNull();
    expect((screen.getByRole('radio', { name: /Zu Fuß/ }) as HTMLInputElement).checked).toBe(true);
    await user.click(screen.getByRole('button', { name: /Keep as planned/ }));
    expect(onKeep).toHaveBeenCalledExactlyOnceWith('egress');
    expect(onAnswer).not.toHaveBeenCalled();
  });

  it('goes on with the next question when one is answered', () => {
    const { view } = pin([toAirport, backHome]);
    // The parent takes the answered question out of the list.
    view.rerender(
      <WayChoices
        questions={[backHome]}
        collapsed={false}
        disabled={false}
        onAnswer={vi.fn()}
        onKeep={vi.fn()}
        onDismiss={vi.fn()}
        onToggle={vi.fn()}
      />,
    );
    expect(screen.getByText('Open question 1 of 1')).toBeTruthy();
    expect(screen.getByText(backHome.title)).toBeTruthy();
  });

  it('can be closed without an answer, and minimised', async () => {
    const { onDismiss, onToggle, onAnswer, onKeep, user } = pin([toAirport, backHome]);
    await user.click(screen.getByRole('button', { name: 'Minimise the question' }));
    expect(onToggle).toHaveBeenCalledOnce();
    await user.click(screen.getByRole('button', { name: 'Close without answering' }));
    expect(onDismiss).toHaveBeenCalledOnce();
    expect(onAnswer).not.toHaveBeenCalled();
    expect(onKeep).not.toHaveBeenCalled();
  });

  it('is one line while the user writes about something else', async () => {
    const { onToggle, onDismiss, user } = pin([toAirport, backHome], { collapsed: true });
    const bar = within(screen.getByRole('region', { name: 'Open questions' }));
    expect(bar.getByText('2 open questions')).toBeTruthy();
    expect(bar.getByText(toAirport.title)).toBeTruthy();
    expect(screen.queryByRole('radio')).toBeNull();
    await user.click(bar.getByRole('button', { expanded: false }));
    expect(onToggle).toHaveBeenCalledOnce();
    // The X is there in one line too.
    await user.click(bar.getByRole('button', { name: 'Close without answering' }));
    expect(onDismiss).toHaveBeenCalledOnce();
  });

  it('shows nothing when no question is open', () => {
    pin([]);
    expect(screen.queryByRole('region', { name: 'Open questions' })).toBeNull();
  });

  it('cannot be answered while a message is on its way', () => {
    pin([toAirport], { disabled: true });
    expect((screen.getByRole('group') as HTMLFieldSetElement).disabled).toBe(true);
  });

  it('tells a question from the same question with other answers', () => {
    const chosen = { ...toAirport, options: toAirport.options.map((option) => ({ ...option, chosen: !option.chosen })) };
    // What is planned does not make it another question; other times do.
    expect(questionSignature(chosen)).toBe(questionSignature(toAirport));
    const later = {
      ...toAirport,
      options: toAirport.options.map((option) => ({ ...option, label: option.label.replace('03:', '05:') })),
    };
    expect(questionSignature(later)).not.toBe(questionSignature(toAirport));
    expect(questionSignature(backHome)).not.toBe(questionSignature(toAirport));
  });
});

// The answer the backend writes with those choices (backend/agent/texts.py, `way_choices`).
const ANSWER = [
  'Danke, ich habe deine Adresse gespeichert.',
  'Start: Kollwitzplatz, Berlin, Deutschland',
  'Weg zum Flughafen (Bahn und Bus): 03:15–04:00 Uhr, 45 min',
  'Zum Flughafen gibt es diese Möglichkeiten:',
  '   1. 03:15–04:00 Uhr · 45 min · ohne Umstieg · S9',
  '   2. 03:00–04:00 Uhr · 1 h 00 min · 1 Umstieg · M4, RE8',
  '   Taxi: 03:30–04:00 Uhr · 30 min · etwa 61,00 € insgesamt (geschätzt)',
  'Ehrlich gesagt würde ich hier ein Taxi nehmen: die Fahrt liegt mitten in der Nacht.',
  'Eingeplant ist Möglichkeit 1. Sag „Taxi zum Flughafen“ oder zum Beispiel „Variante 2“, wenn du es anders möchtest.',
  'Rückweg nach Hause (Bahn und Bus): am 27.05. 16:05–16:50 Uhr, 45 min',
  'Nach Hause am 27.05. gibt es diese Möglichkeiten:',
  '   1. 16:05–16:50 Uhr · 45 min · ohne Umstieg · S9',
  '   Taxi: 16:05–16:35 Uhr · 30 min · etwa 61,00 € insgesamt (geschätzt)',
  'Eingeplant ist die Fahrt mit Bahn und Bus. Sag „Taxi nach Hause“, wenn du es anders möchtest.',
  '— Unterkunft —',
  'Weißt du schon, wo du in Lissabon unterkommst?',
].join('\n');

describe('aroundChoices', () => {
  it('leaves the lists of ways to the pinned question', () => {
    const { before, after } = aroundChoices(ANSWER, [toAirport.advice, backHome.advice]);
    // What was planned stays as facts; the window goes where the first list was.
    expect(before.map((block) => block.kind)).toEqual(['text', 'fact', 'fact']);
    expect(after.map((block) => block.kind)).toEqual(['fact', 'heading', 'question']);
    expect(after[1]).toEqual({ kind: 'heading', text: 'Unterkunft' });
    const text = JSON.stringify([before, after]);
    for (const gone of ['Möglichkeiten', 'Eingeplant ist', 'Ehrlich gesagt', 'M4, RE8', '61,00'])
      expect(text).not.toContain(gone);
    for (const kept of ['Kollwitzplatz', 'Weg zum Flughafen', 'Rückweg nach Hause', 'unterkommst'])
      expect(text).toContain(kept);
  });

  it('leaves out a list without numbers too: a walk and a taxi', () => {
    const answer = [
      'Unterkunft: Rua Augusta 10, 1100-053 Lisboa',
      'Zur Unterkunft gibt es diese Möglichkeiten:',
      '   Zu Fuß: 13:50–13:58 Uhr · 8 min',
      '   Taxi: 13:50–14:00 Uhr · 10 min · etwa 6,00 € insgesamt (geschätzt)',
      'Eingeplant ist der Fußweg, weil er kurz ist. Sag „Taxi“, wenn du es anders möchtest.',
    ].join('\n');
    const { before, after } = aroundChoices(answer);
    expect(before).toEqual([
      { kind: 'fact', label: 'Unterkunft', value: 'Rua Augusta 10, 1100-053 Lisboa', details: [] },
    ]);
    expect(after).toEqual([]);
  });

  it('keeps an answer without lists of ways as it is', () => {
    const answer = 'Gern. An welchem Tag möchtest du das machen?';
    expect(aroundChoices(answer)).toEqual({ before: parseMessage(answer), after: [] });
  });

  it('keeps an advice that belongs to no question', () => {
    const answer = [
      'Zum Flughafen gibt es diese Möglichkeiten:',
      '   1. 03:15–04:00 Uhr · 45 min',
      'Ehrlich gesagt ist der Weg zu Fuß hier schneller.',
    ].join('\n');
    expect(aroundChoices(answer, [null]).after).toEqual([
      { kind: 'tip', text: 'Ehrlich gesagt ist der Weg zu Fuß hier schneller.' },
    ]);
  });
});

describe('headings', () => {
  it('sets a new part of the conversation apart', () => {
    const blocks = parseMessage('Eingetragen: Castelo am Di., 25.05.\n— Unterkunft —\nBrauchst du Hilfe bei der Unterkunft?');
    expect(blocks.map((block) => block.kind)).toEqual(['fact', 'heading', 'question']);
    // A dash in a sentence is no heading.
    expect(parseMessage('Das Museum — sehr beliebt — ist montags zu.')[0].kind).toBe('text');
  });
});
