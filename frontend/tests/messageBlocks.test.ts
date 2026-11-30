import { describe, expect, it } from 'vitest';
import { aroundResults, parseMessage } from '../src/features/chat/messageBlocks';
import { clampColumns } from '../src/features/chat/useColumns';

// Answers as the backend writes them (backend/agent/texts.py).
const WAYS = [
  'Danke, ich habe deine Adresse gespeichert und den Weg zum Flughafen geplant:',
  'Start: Kollwitzplatz, Berlin, Deutschland',
  'Zum Flughafen gibt es diese Möglichkeiten:',
  '   1. 02:59–04:09 Uhr · 1 h 10 min · ohne Umstieg · 30 min zu Fuß · S9',
  '   2. 02:46–04:06 Uhr · 1 h 20 min · 2 Umstiege · 17 min zu Fuß · N40, N6, N7X',
  '   Taxi: 03:25–04:10 Uhr · 45 min · etwa 67,00 € insgesamt (geschätzt)',
  'Ehrlich gesagt würde ich hier ein Taxi nehmen: die Fahrt liegt mitten in der Nacht.',
  'Eingeplant ist Möglichkeit 1. Sag „Taxi“ oder zum Beispiel „Variante 2“, wenn du es anders möchtest.',
  'Wo übernachtest du in München? Mit der Adresse plane ich den Weg vom Flughafen dorthin.',
].join('\n');

const SEARCH = [
  'Für deinen Hin- und Rückflug von Berlin nach München habe ich zwei Optionen gefunden:',
  '1. 543,00 € pro Person für Hin- und Rückflug · Empfehlung',
  '   Hin: 270,00 € pro Person · 1 h 10 min · direkt · ab 01.12.2026 06:10 Uhr',
  '   Zurück: 273,00 € pro Person · 1 h 10 min · direkt · ab 04.12.2026 21:30 Uhr',
  '   Achtung: nur 35 min Umsteigezeit',
  '2. 610,00 € pro Person für Hin- und Rückflug',
  'Welche Verbindung möchtest du nehmen?',
].join('\n');

describe('parseMessage', () => {
  it('lays out the ways to choose from', () => {
    const blocks = parseMessage(WAYS);
    expect(blocks.map((block) => block.kind)).toEqual([
      'text', 'fact', 'options', 'tip', 'text', 'question',
    ]);
    expect(blocks[1]).toEqual({
      kind: 'fact', label: 'Start', value: 'Kollwitzplatz, Berlin, Deutschland', details: [],
    });
    const list = blocks[2];
    if (list.kind !== 'options') throw new Error('expected a list');
    expect(list.title).toBe('Zum Flughafen gibt es diese Möglichkeiten');
    expect(list.items.map((item) => [item.number, item.label, item.main])).toEqual([
      [1, null, '02:59–04:09 Uhr'],
      [2, null, '02:46–04:06 Uhr'],
      [null, 'Taxi', '03:25–04:10 Uhr'],
    ]);
    expect(list.items[0].parts).toEqual(['1 h 10 min', 'ohne Umstieg', '30 min zu Fuß', 'S9']);
    expect(blocks[3]).toMatchObject({ kind: 'tip' });
  });

  it('keeps the lines below a connection with it and sets the question apart', () => {
    const blocks = parseMessage(SEARCH);
    expect(blocks.map((block) => block.kind)).toEqual(['text', 'options', 'question']);
    const list = blocks[1];
    if (list.kind !== 'options') throw new Error('expected a list');
    // The sentence before the list is a sentence, not a heading.
    expect(list.title).toBeNull();
    expect(list.items).toHaveLength(2);
    expect(list.items[0].notes).toEqual([
      { label: 'Hin', text: '270,00 € pro Person · 1 h 10 min · direkt · ab 01.12.2026 06:10 Uhr', warning: false },
      { label: 'Zurück', text: '273,00 € pro Person · 1 h 10 min · direkt · ab 04.12.2026 21:30 Uhr', warning: false },
      { label: 'Achtung', text: 'nur 35 min Umsteigezeit', warning: true },
    ]);
  });

  it('puts the legs of a way under its fact', () => {
    const blocks = parseMessage([
      'Alles klar:',
      'Weg zum Flughafen (Bahn und Bus): 08:31–09:13 Uhr, 42 min',
      '   08:31 Fußweg bis S+U Alexanderplatz',
      '   08:33 RE2 bis S Ostkreuz',
      'Bestell das Taxi rechtzeitig vor.',
    ].join('\n'));
    expect(blocks[1]).toEqual({
      kind: 'fact',
      label: 'Weg zum Flughafen (Bahn und Bus)',
      value: '08:31–09:13 Uhr, 42 min',
      details: ['08:31 Fußweg bis S+U Alexanderplatz', '08:33 RE2 bis S Ostkreuz'],
    });
    expect(blocks[2].kind).toBe('tip');
  });

  it('leaves ordinary sentences alone, also with a colon or a question', () => {
    expect(parseMessage('Von wo möchtest du starten?')).toEqual([
      { kind: 'text', text: 'Von wo möchtest du starten?' },
    ]);
    expect(parseMessage('Kurz gesagt: das geht. Noch etwas?')).toEqual([
      { kind: 'text', text: 'Kurz gesagt: das geht. Noch etwas?' },
    ]);
    expect(parseMessage('')).toEqual([]);
  });

  it('drops nothing: every line of the answer ends up in a block', () => {
    const text = JSON.stringify(parseMessage(WAYS + '\n' + SEARCH));
    for (const piece of ['Kollwitzplatz', 'N40, N6, N7X', '67,00 €', 'Variante 2', '610,00 €', 'Umsteigezeit'])
      expect(text).toContain(piece);
  });
});

describe('aroundResults', () => {
  it('lets the result cards take the place of the list of connections', () => {
    const { before, after } = aroundResults(parseMessage(SEARCH));
    expect(before.map((block) => block.kind)).toEqual(['text']);
    expect(after.map((block) => block.kind)).toEqual(['question']);
  });

  it('keeps an indented list of ways, which has no cards', () => {
    const blocks = parseMessage(WAYS);
    expect(aroundResults(blocks)).toEqual({ before: blocks, after: [] });
  });
});

describe('clampColumns', () => {
  it('keeps every column at least as wide as its minimum', () => {
    // 1600 px wide: chat at least 290, plan 360, map 300.
    expect(clampColumns({ chat: 0.05, plan: 0.38 }, 'chat', 1600).chat).toBeCloseTo(290 / 1600);
    const wide = clampColumns({ chat: 0.9, plan: 0.38 }, 'chat', 1600);
    expect(wide.chat).toBeCloseTo(1 - 660 / 1600);
    expect(wide.plan).toBeCloseTo(360 / 1600);
    const plan = clampColumns({ chat: 0.26, plan: 0.9 }, 'plan', 1600);
    expect(plan).toEqual({ chat: 0.26, plan: 1 - 0.26 - 300 / 1600 });
  });
});
