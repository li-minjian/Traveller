// @vitest-environment jsdom
/// <reference types="vitest/jsdom" />
import { cleanup, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { WayChoice } from '../src/api/client';
import { WayChoices } from '../src/features/chat/WayChoices';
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

describe('WayChoices', () => {
  it('asks one question after the other and sends only what was changed', async () => {
    const onConfirm = vi.fn();
    render(<WayChoices choices={[toAirport, backHome]} disabled={false} onConfirm={onConfirm} />);
    const user = userEvent.setup();

    // Question 1: the planned way is selected already, the advice belongs to this question.
    expect(screen.getByText('Question 1 of 2')).toBeTruthy();
    expect(screen.getByText(toAirport.title)).toBeTruthy();
    expect(screen.getAllByRole('radio')).toHaveLength(3);
    expect((screen.getAllByRole('radio')[0] as HTMLInputElement).checked).toBe(true);
    expect(screen.getByText('Planned')).toBeTruthy();
    expect(screen.getByText(/mitten in der Nacht/)).toBeTruthy();
    // The means of transport is set apart from the times.
    expect(screen.getByText('Taxi')).toBeTruthy();
    expect(screen.getByText('03:30–04:00 Uhr')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Confirm/ })).toBeNull();

    await user.click(screen.getByRole('radio', { name: /Taxi/ }));
    await user.click(screen.getByRole('button', { name: /Next/ }));

    // Question 2: no advice here; left as planned.
    expect(screen.getByText('Question 2 of 2')).toBeTruthy();
    expect(screen.getByText(backHome.title)).toBeTruthy();
    expect(screen.queryByText(/mitten in der Nacht/)).toBeNull();
    expect(screen.getAllByRole('radio')).toHaveLength(2);

    // Back keeps the answer of question 1.
    await user.click(screen.getByRole('button', { name: /Back/ }));
    expect((screen.getByRole('radio', { name: /Taxi/ }) as HTMLInputElement).checked).toBe(true);
    await user.click(screen.getByRole('button', { name: /Next/ }));

    await user.click(screen.getByRole('button', { name: /Confirm/ }));
    expect(onConfirm).toHaveBeenCalledExactlyOnceWith({ access: 'mode:taxi' });
  });

  it('sends several changed ways in one go', async () => {
    const onConfirm = vi.fn();
    render(<WayChoices choices={[toAirport, backHome]} disabled={false} onConfirm={onConfirm} />);
    const user = userEvent.setup();
    await user.click(screen.getByRole('radio', { name: /M4, RE8/ }));
    await user.click(screen.getByRole('button', { name: /Next/ }));
    await user.click(screen.getByRole('radio', { name: /Taxi/ }));
    await user.click(screen.getByRole('button', { name: /Confirm/ }));
    expect(onConfirm).toHaveBeenCalledExactlyOnceWith({
      access: 'option:2',
      return_egress: 'mode:taxi',
    });
  });

  it('keeps the plan without asking the backend when nothing was changed', async () => {
    const onConfirm = vi.fn();
    render(<WayChoices choices={[toHotel]} disabled={false} onConfirm={onConfirm} />);
    const user = userEvent.setup();
    // A single question is confirmed at once; the walk is what is planned.
    expect(screen.getByText('Question 1 of 1')).toBeTruthy();
    expect((screen.getByRole('radio', { name: /Zu Fuß/ }) as HTMLInputElement).checked).toBe(true);
    await user.click(screen.getByRole('button', { name: /Confirm/ }));
    expect(onConfirm).not.toHaveBeenCalled();
    // What stays planned is said back.
    const kept = screen.getByRole('region', { name: 'Your ways' });
    expect(within(kept).getByText('Kept as planned')).toBeTruthy();
    expect(within(kept).getByText(toHotel.title)).toBeTruthy();
    expect(within(kept).getByText('Zu Fuß: 13:50–13:58 Uhr · 8 min')).toBeTruthy();
    expect(screen.queryByRole('radio')).toBeNull();
  });

  it('cannot be answered while a message is on its way', () => {
    render(<WayChoices choices={[toAirport]} disabled onConfirm={vi.fn()} />);
    expect((screen.getByRole('group') as HTMLFieldSetElement).disabled).toBe(true);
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
  it('leaves the lists of ways to the question window', () => {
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
