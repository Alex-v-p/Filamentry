/**
 * The lines of the form can change while it is open or kept: another plate, a slot that was named,
 * a spool that turned out to be in the print. Typed grams belong to what they were typed for:
 *
 * - They go to another line only when exactly one can be meant: the line of the same spool or, for
 *   an unknown one, the only line that is new since then and has the same slot.
 * - Otherwise they are kept in `Answers.kept` and shown, and try again with every change of lines.
 * - A line that kept grams may be about gets no estimate.
 *
 * Pure. A swap keeps the line, so its grams stay with it, see `AmountAnswer.stay`.
 */
import type { AddedLine, Answers, KeptAnswer, LineAnswer } from './answers';
import type { FormLine } from './api-types';
import { formLineKeys, leftOutOf, placeOfKey, sameLines } from './line-values';

/** The lines as they are now, with what is on them. */
interface Lines {
  server: readonly FormLine[];

  keys: readonly string[];

  answers: Readonly<Record<string, LineAnswer>>;
}

/** The same object when nothing has to move. */
export function carriedOver(answers: Answers, server: readonly FormLine[]): Answers {
  const keys = formLineKeys(server);
  const given: Lines = { server, keys, answers: answers.lines };
  const stay: Record<string, LineAnswer> = {};
  const homeless: KeptAnswer[] = [];
  const added: AddedLine[] = [];

  for (const [key, answer] of Object.entries(answers.lines)) {
    if (isStillThere({ key, answer }, given)) {
      stay[key] = answer;
    } else {
      homeless.push({ key, answer });
    }
  }

  for (const line of answers.added) {
    const { id, spool, ...answer } = line;

    if (
      spool &&
      linesOfSpool(spool.spool_id, given).some((index) => !answer.of?.lines.includes(keys[index]))
    ) {
      homeless.push({ key: `${spool.spool_id}:-:1`, answer: { ...answer, lineId: id } });
    } else {
      added.push(line);
    }
  }

  const lines = { ...given, answers: stay };
  const before = answers.kept ?? [];
  // What was typed last goes first, and a spool that is known before one that isn't.
  const waiting = [...homeless, ...before].sort(
    (first, second) => Number(!typedSpool(first)) - Number(!typedSpool(second)),
  );
  const kept: KeptAnswer[] = [];

  for (const one of waiting) {
    const index = homeOf(one, lines);

    if (index !== null) {
      stay[keys[index]] = { ...stay[keys[index]], ...answerOn(one, index, lines) };
    } else if (leftOutOf(one.answer.amount)) {
      kept.push(one);
    }
  }

  const isUnchanged = homeless.length === 0 && kept.length === before.length;

  return isUnchanged ? answers : { ...answers, lines: stay, added, kept };
}

/** The keys of the lines that kept grams may be about. */
export function linesWithKeptGrams(answers: Answers, server: readonly FormLine[]): Set<string> {
  const keys = formLineKeys(server);
  const lines: Lines = { server, keys, answers: answers.lines };
  const places = (answers.kept ?? []).flatMap((one) => {
    const spoolId = typedSpool(one);

    if (spoolId) {
      return linesOfSpool(spoolId, lines);
    }

    return [...linesOfPlace(one.key, keys), ...newLinesAt(one, lines)];
  });

  return new Set(places.map((index) => keys[index]));
}

/** Whether an answer still has the line that it was given on. */
function isStillThere({ key, answer }: KeptAnswer, lines: Lines): boolean {
  const chosen = answer.spool?.spool_id;
  // The spool that the owner chose here can have a line of its own by now.
  const isElsewhere =
    !!chosen &&
    linesOfSpool(chosen, lines).some(
      (index) => lines.keys[index] !== key && !answer.of?.lines.includes(lines.keys[index]),
    );

  return lines.keys.includes(key) && isSamePlace({ key, answer }, lines.keys) && !isElsewhere;
}

/** One of several unknown spools can't be told apart from the others once their number changed. */
function isSamePlace({ key, answer }: KeptAnswer, keys: readonly string[]): boolean {
  return !answer.of || sameLines(key, keys) === sameLines(key, answer.of.lines);
}

/** The one line that these grams can be about, while nothing was typed there. */
function homeOf(one: KeptAnswer, lines: Lines): number | null {
  const found = candidates(one, lines);
  const [index] = found;

  return found.length === 1 && !lines.answers[lines.keys[index]]?.amount ? index : null;
}

function candidates(one: KeptAnswer, lines: Lines): number[] {
  const { key, answer } = one;
  const spoolId = typedSpool(one);
  const ofSpool = spoolId ? linesOfSpool(spoolId, lines) : [];

  if (ofSpool.length > 0 || !isUnknownPlace(key)) {
    return ofSpool;
  }

  // Of an unknown spool only the place is known. A spool that was chosen on it goes along, so the
  // line may not have another one by now.
  const isUntouched = (index: number) => lines.answers[lines.keys[index]]?.spool === undefined;

  if (lines.keys.includes(key) && isSamePlace(one, lines.keys)) {
    return [lines.keys.indexOf(key)].filter(isUntouched);
  }

  const before = answer.of?.lines ?? [];
  const { channel } = placeOfKey(key);
  // Without a slot it can't be told apart from any other unknown spool of the print.
  const mistakable =
    channel === null ? before.filter(isUnknownPlace).length : sameLines(key, before);
  const isNowSeveral = linesOfPlace(key, lines.keys).length > 0;
  const fresh = newLinesAt(one, lines);

  return mistakable === 1 && !isNowSeveral && fresh.length === 1 ? fresh.filter(isUntouched) : [];
}

/** What goes to the line: the spool that was chosen too, unless the line has that one itself. */
function answerOn({ answer }: KeptAnswer, index: number, lines: Lines): LineAnswer {
  const { amount, weighed, spool } = answer;
  const line = lines.server[index];
  const isChosenHere = !!spool && !linesOfSpool(spool.spool_id, lines).includes(index);
  const label = (isChosenHere ? spool : spoolOn(index, lines))?.label ?? 'Unknown spool';

  return {
    ...(answer.lineId && { lineId: answer.lineId }),
    ...(amount && { amount }),
    ...(weighed && { weighed }),
    ...(isChosenHere && { spool }),
    ...(spool === null && line.spool === null && { spool }),
    of: { label, lines: [...lines.keys] },
  };
}

/** Null: typed for "Unknown spool". */
function typedSpool({ key, answer }: KeptAnswer): string | null {
  return answer.spool !== undefined ? (answer.spool?.spool_id ?? null) : placeOfKey(key).spoolId;
}

function isUnknownPlace(key: string): boolean {
  return placeOfKey(key).spoolId === null;
}

function spoolOn(index: number, { server, keys, answers }: Lines) {
  const chosen = answers[keys[index]]?.spool;

  return chosen !== undefined ? chosen : server[index].spool;
}

function linesOfSpool(spoolId: string, lines: Lines): number[] {
  return indexesOf(lines.keys, (_, index) => spoolOn(index, lines)?.spool_id === spoolId);
}

function linesOfPlace(key: string, keys: readonly string[]): number[] {
  return indexesOf(keys, (one) => sameLines(key, [one]) === 1);
}

/** The lines that came after the grams were typed, in the same slot if that is known. */
function newLinesAt({ key, answer }: KeptAnswer, { keys, server }: Lines): number[] {
  const { channel } = placeOfKey(key);
  const before = answer.of?.lines ?? [];

  return indexesOf(
    keys,
    (one, index) =>
      !before.includes(one) && (channel === null || server[index].channel === channel),
  );
}

function indexesOf(
  keys: readonly string[],
  matches: (key: string, index: number) => boolean,
): number[] {
  return keys.flatMap((key, index) => (matches(key, index) ? [index] : []));
}
