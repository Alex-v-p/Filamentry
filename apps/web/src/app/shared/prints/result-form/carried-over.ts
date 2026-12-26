/**
 * The lines of the form can change while it is open or kept: another plate, a slot that was named, a
 * swap, a spool that turned out to be in the print. Whatever was typed goes along to the line it is
 * about. Where no line is, it stays readable, and no estimate takes its place. Pure.
 */
import type { AddedLine, AmountAnswer, Answers, LeftOut, LineAnswer, TypedOn } from './answers';
import type { FormLine, SpoolRef } from './api-types';
import { formLineKeys, leftOutOf, placeOfKey, sameLines } from './line-values';

/** An answer whose line isn't there any more. */
interface Moving {
  answer: LineAnswer;

  spool: Pick<TypedOn, 'spoolId' | 'label'>;

  channel: number | null;

  /** The server had named no spool on its line. */
  wasUnknown: boolean;

  /** One of several unknown spools: nobody can tell which line it is now. */
  isAmbiguous: boolean;
}

/** The same object when every answer still has its line. */
export function carriedOver(answers: Answers, lines: readonly FormLine[]): Answers {
  const keys = formLineKeys(lines);
  const { stay, moving, added } = sortOut(answers, lines, keys);

  if (moving.length === 0) {
    return answers;
  }

  const placed = placeAll(moving, stay, lines, keys);

  return {
    ...answers,
    lines: placed.lines,
    added,
    leftOver: [...(answers.leftOver ?? []), ...placed.leftOver],
  };
}

function sortOut(answers: Answers, lines: readonly FormLine[], keys: readonly string[]) {
  const stay: Record<string, LineAnswer> = {};
  const moving: Moving[] = [];
  const added: AddedLine[] = [];
  const onLines = lines.map((line, index) => spoolOn(line, answers.lines[keys[index]]));

  for (const [key, answer] of Object.entries(answers.lines)) {
    const chosen = answer.spool?.spool_id;
    // The spool that the owner chose here has a line of its own now.
    const isTaken =
      !!chosen && onLines.some((spoolId, index) => keys[index] !== key && spoolId === chosen);
    const isAmbiguous = isOneOfSeveral(key, answer.amount, keys);

    if (keys.includes(key) && !isTaken && !isAmbiguous) {
      stay[key] = answer;
    } else {
      moving.push({ ...movingFrom(key, answer), isAmbiguous });
    }
  }

  for (const line of answers.added) {
    if (line.spool && onLines.includes(line.spool.spool_id)) {
      const { amount, weighed } = line;

      moving.push({
        answer: { amount, weighed },
        spool: nameOf(line.spool),
        channel: null,
        wasUnknown: false,
        isAmbiguous: false,
      });
    } else {
      added.push(line);
    }
  }

  return { stay, moving, added };
}

function spoolOn(line: FormLine, answer: LineAnswer | undefined): string | null {
  const spool = answer?.spool !== undefined ? answer.spool : line.spool;

  return spool?.spool_id ?? null;
}

function isOneOfSeveral(
  key: string,
  amount: AmountAnswer | undefined,
  keys: readonly string[],
): boolean {
  if (!amount?.of || amount.isElsewhere || amount.of.sameLines < 2) {
    return false;
  }

  return sameLines(key, keys) !== amount.of.sameLines;
}

function movingFrom(key: string, answer: LineAnswer): Omit<Moving, 'isAmbiguous'> {
  const place = placeOfKey(key);
  const { amount } = answer;
  const typedOn = amount?.of ?? { spoolId: place.spoolId, label: 'another spool' };

  return {
    answer,
    spool: answer.spool === undefined || amount?.isElsewhere ? typedOn : nameOf(answer.spool),
    channel: place.channel,
    wasUnknown: place.spoolId === null,
  };
}

function nameOf(spool: SpoolRef | null): Pick<TypedOn, 'spoolId' | 'label'> {
  return { spoolId: spool?.spool_id ?? null, label: spool?.label ?? 'Unknown spool' };
}

/** The surest match first, for all of them, so that no guess takes the line of another one. */
function placeAll(
  moving: readonly Moving[],
  stay: Readonly<Record<string, LineAnswer>>,
  lines: readonly FormLine[],
  keys: readonly string[],
): { lines: Record<string, LineAnswer>; leftOver: LeftOut[] } {
  const placed = { ...stay };
  const leftOver: LeftOut[] = [];
  let open = [...moving];

  const spoolAt = (index: number) => spoolOn(lines[index], placed[keys[index]]);

  function place(
    finds: (one: Moving, index: number) => boolean,
    answerFor: (one: Moving, index: number) => LineAnswer,
  ): void {
    open = open.filter((one) => {
      const index = keys.findIndex((key, at) => !placed[key]?.amount && finds(one, at));

      if (index === -1) {
        return true;
      }

      placed[keys[index]] = { ...placed[keys[index]], ...answerFor(one, index) };

      return false;
    });
  }

  function onAnotherSpool(one: Moving, index: number): LineAnswer {
    const { spool } = one.answer;
    const isElsewhere = lines.some((_, at) => at !== index && spoolAt(at) === spool?.spool_id);

    return {
      ...(spool !== undefined && !(spool && isElsewhere) && { spool }),
      ...(one.answer.amount && { amount: { ...one.answer.amount, of: typedOn(one) } }),
    };
  }

  place(
    (one, index) => one.spool.spoolId !== null && one.spool.spoolId === spoolAt(index),
    ({ answer, ...one }) => ({
      ...(answer.weighed && { weighed: answer.weighed }),
      ...(answer.amount && {
        amount: { ...answer.amount, of: typedOn(one), isElsewhere: undefined },
      }),
    }),
  );

  // Grams that already stood under the line of another spool don't become those of a third one.
  const canMove = (one: Moving) => !one.isAmbiguous && !one.answer.amount?.isElsewhere;

  place(
    (one, index) => canMove(one) && one.channel !== null && one.channel === lines[index].channel,
    onAnotherSpool,
  );
  place(
    (one, index) => canMove(one) && (one.wasUnknown || spoolAt(index) === null),
    onAnotherSpool,
  );

  // No line is about it: only what was typed is kept, to be read.
  open = open.filter((one) => leftOutOf(one.answer.amount) !== null);
  place(
    () => true,
    (one) => ({ amount: { ...one.answer.amount!, of: typedOn(one), isElsewhere: true } }),
  );

  for (const one of open) {
    leftOver.push({ ...leftOutOf(one.answer.amount)!, spool: one.spool.label });
  }

  return { lines: placed, leftOver };
}

function typedOn({ spool }: Pick<Moving, 'spool'>): TypedOn {
  return { ...spool, sameLines: 1 };
}
