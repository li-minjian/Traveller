/**
 * An answer of the agent as blocks, so the chat can lay it out instead of
 * showing one run of text.
 *
 * The agent writes plain text: a sentence of its own, then lines the backend
 * appends (backend/agent/texts.py): numbered connections or ways, facts such
 * as "Start: …", an honest hint, the next question. Those lines follow fixed
 * patterns; everything that fits none of them stays ordinary text, so nothing
 * of an answer is ever dropped.
 */

export type OptionNote = {
  label: string | null;
  text: string;
  warning: boolean;
};

/** One entry of a list: a connection, a way, or "Taxi: …". */
export type OptionItem = {
  number: number | null;
  /** For an entry without a number, e.g. "Taxi". */
  label: string | null;
  /** The first part, e.g. the time span or the price. */
  main: string;
  /** The further parts, written with " · " between them. */
  parts: string[];
  /** Indented lines below the entry, e.g. "Hin: …" or "Achtung: …". */
  notes: OptionNote[];
};

export type Block =
  | { kind: 'text'; text: string }
  | { kind: 'question'; text: string }
  /** "— Unterkunft —": the agent moves on to another part of the trip. */
  | { kind: 'heading'; text: string }
  | { kind: 'tip'; text: string }
  | { kind: 'fact'; label: string; value: string; details: string[] }
  | { kind: 'options'; title: string | null; indent: number; items: OptionItem[] };

/**
 * Lines the backend starts with a fixed label: a place, a flight, a way, an
 * entry of a day that was added, moved or removed, the ways of a day
 * ("Wege am Samstag, 22.05.: 3 Wege geplant", with one indented line per way),
 * and where a day starts and ends ("Tagesablauf am Samstag, 22.05.: …").
 */
const FACT =
  /^(Start|Unterkunft|Flug|Rückflug|Eingetragen|Verschoben|Gestrichen|Weg zum Flughafen \([^)]*\)|Weg zur Unterkunft \([^)]*\)|Rückweg zum Flughafen \([^)]*\)|Rückweg nach Hause \([^)]*\)|Wege am [^:]{1,30}|Tagesablauf am [^:]{1,30}):\s+(.+)$/;
/** Lines that are advice, not data. */
const TIP = /^(Ehrlich gesagt|Bestell das Taxi)/;
/** A small heading the backend sets before the next topic. */
const HEADING = /^—\s+(.{1,40}?)\s+—$/;
/** The line above the ways to choose from, and the line that names the planned one. */
const WAYS_TITLE = /gibt es diese Möglichkeiten:$/;
const WAYS_PLANNED = /^Eingeplant ist /;
const NUMBERED = /^(\d+)\.\s+(.+)$/;
const LABELLED = /^([^:·]{1,24}):\s+(.+)$/;
/** A heading of a list is short; a whole sentence before a list stays text. */
const MAX_TITLE = 70;

function item(text: string, number: number | null, label: string | null): OptionItem {
  const [main, ...parts] = text.split(' · ');
  return { number, label, main, parts, notes: [] };
}

function parseLines(lines: string[]): Block[] {
  const blocks: Block[] = [];
  for (const raw of lines) {
    const line = raw.trim();
    if (line === '') continue;
    const indent = raw.length - raw.trimStart().length;
    const last = blocks[blocks.length - 1];

    const numbered = NUMBERED.exec(line);
    if (numbered) {
      let list = last?.kind === 'options' && last.indent === indent ? last : null;
      if (!list) {
        let title: string | null = null;
        if (last?.kind === 'text' && last.text.endsWith(':') && last.text.length <= MAX_TITLE) {
          title = last.text.slice(0, -1);
          blocks.pop();
        }
        list = { kind: 'options', title, indent, items: [] };
        blocks.push(list);
      }
      list.items.push(item(numbered[2], Number(numbered[1]), null));
      continue;
    }

    if (indent > 0 && last?.kind === 'options' && last.items.length > 0) {
      const labelled = LABELLED.exec(line);
      if (labelled && indent <= last.indent) {
        // On the level of the numbers: an entry of its own, e.g. "Taxi: …".
        last.items.push(item(labelled[2], null, labelled[1]));
      } else {
        last.items[last.items.length - 1].notes.push({
          label: labelled?.[1] ?? null,
          text: labelled?.[2] ?? line,
          warning: labelled?.[1] === 'Achtung',
        });
      }
      continue;
    }

    if (indent > 0 && last?.kind === 'fact') {
      last.details.push(line);
      continue;
    }

    const heading = HEADING.exec(line);
    const fact = FACT.exec(line);
    if (heading) blocks.push({ kind: 'heading', text: heading[1] });
    else if (fact) blocks.push({ kind: 'fact', label: fact[1], value: fact[2], details: [] });
    else if (TIP.test(line)) blocks.push({ kind: 'tip', text: line });
    else blocks.push({ kind: 'text', text: line });
  }
  return blocks;
}

/**
 * The answer usually ends with the next question ("Wo übernachtest du? Mit
 * der Adresse plane ich …"): set it apart, unless it is all the answer says.
 */
function markQuestion(blocks: Block[], alone: boolean): Block[] {
  const end = blocks[blocks.length - 1];
  if (end?.kind === 'text' && end.text.includes('?') && !alone)
    blocks[blocks.length - 1] = { kind: 'question', text: end.text };
  return blocks;
}

export function parseMessage(content: string): Block[] {
  const blocks = parseLines(content.split('\n'));
  return markQuestion(blocks, blocks.length <= 1);
}

/**
 * Splits an answer that comes with ways to choose from: the lists of ways,
 * their advice and "Eingeplant ist …" are left out, because the question
 * window shows the same ways as answers to click. The window goes where the
 * first list was.
 */
export function aroundChoices(
  content: string,
  advice: (string | null)[] = [],
): { before: Block[]; after: Block[] } {
  const known = new Set(advice.filter((text): text is string => Boolean(text)));
  const before: string[] = [];
  const after: string[] = [];
  let found = false;
  let inList = false;
  for (const raw of content.split('\n')) {
    const line = raw.trim();
    const indented = raw.length > raw.trimStart().length;
    if (WAYS_TITLE.test(line)) {
      found = true;
      inList = true;
      continue;
    }
    if (inList && indented) continue;
    inList = false;
    if (found && (WAYS_PLANNED.test(line) || known.has(line))) continue;
    (found ? after : before).push(raw);
  }
  if (!found) return { before: parseMessage(content), after: [] };
  const first = parseLines(before);
  const rest = parseLines(after);
  return { before: first, after: markQuestion(rest, first.length + rest.length <= 1) };
}

/**
 * Splits an answer that comes with result cards: the numbered list of
 * connections is left out, because the cards show the same connections, and
 * the cards go where the list was.
 */
export function aroundResults(blocks: Block[]): { before: Block[]; after: Block[] } {
  const index = blocks.findIndex((block) => block.kind === 'options' && block.indent === 0);
  if (index === -1) return { before: blocks, after: [] };
  return { before: blocks.slice(0, index), after: blocks.slice(index + 1) };
}
