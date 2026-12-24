/**
 * The line above the list and the sentences under it, all made from the server's reasons (D4,
 * "Totals" and "Unavailable spools under the list").
 */
import { formatTime } from '../../../core/format/instant';
import { groupThousands } from '../../../shared/ui/numbers/amounts';
import type { FilamentList, ShownList, SpoolRef } from '../data/filament-types';
import { roundedGrams } from '../text/amount-text';

type Total = NonNullable<FilamentList['free_total']>;

type InTheWay = FilamentList['in_the_way'][number];

type NotCounted = Total['not_counted'][number];

const NOT_COUNTED_REASON: Record<NotCounted['reason'], string> = {
  print_running: 'a print is using it',
  print_not_confirmed: 'a print that isn’t confirmed used it',
  print_may_use: 'a print may be using it',
  grams_unknown: 'how much a print used is unknown',
};

/** "Black A", "Black A and White", "Black A, Black C and White". */
export function namesText(names: readonly string[]): string {
  if (names.length < 2) {
    return names[0] ?? '';
  }

  return `${names.slice(0, -1).join(', ')} and ${names.at(-1)}`;
}

const labels = (spools: readonly SpoolRef[]) => spools.map((spool) => spool.label);

/** "2 of 14 spools.", then the total when one material and one colour are left. */
export function totalSentences(list: ShownList): string[] {
  const noun = list.spools_in_use === 1 ? 'spool' : 'spools';
  const counted = `${list.matching} of ${groupThousands(String(list.spools_in_use))} ${noun}.`;
  const total = list.free_total;

  if (!total) {
    return [counted];
  }

  // A sum of nothing but unknown amounts would show unknown as 0 g.
  if (isAllUnknown(list, total)) {
    return [counted];
  }

  const free = roundedGrams(total.free_g, 'free');
  const together = total.is_about ? `About ${free}` : free;
  const most = roundedGrams(total.most_on_one_g, 'free');
  const sentences = [counted, `${together} free together, at most ${most} on one spool.`];

  if (total.not_counted.length > 2) {
    sentences.push(`${total.not_counted.length} spools aren’t counted.`);
  } else {
    for (const one of total.not_counted) {
      sentences.push(`${one.spool.label} isn’t counted, ${NOT_COUNTED_REASON[one.reason]}.`);
    }
  }

  return sentences;
}

/** Spools are there to be added up, and none of them has a known amount. */
function isAllUnknown(list: ShownList, total: Total): boolean {
  const leftOut = new Set(total.not_counted.map((one) => one.spool.id));
  const added = list.items.filter(
    (row) => !(list.counts_own_only && row.spool.is_demo) && !leftOut.has(row.spool.id),
  );

  return (
    added.length > 0 &&
    added.every((row) => row.amount.free_g === null && row.amount.short_g === null)
  );
}

/** `offlineSince`: without a connection, when the print was last known to run. */
export function underListSentences(
  inTheWay: readonly InTheWay[],
  offlineSince: number | null,
): string[] {
  const unknownSpool = inTheWay.filter((one) => one.spools.length === 0 && one.may_use.length);
  const known = inTheWay.filter((one) => one.spools.length > 0);
  const sentences: string[] = [];

  for (const print of known.filter((one) => one.phase === 'running')) {
    sentences.push(runningSentence(print, offlineSince));
  }

  // Several ended prints share one sentence: it names spools, not prints.
  const ended = known.filter((one) => one.phase === 'ended');

  if (ended.length) {
    sentences.push(endedSentence(ended));
  }

  for (const print of known.filter((one) => one.phase === 'grams_unknown')) {
    const them = print.spools.length === 1 ? 'it' : 'them';

    sentences.push(
      `How much ${print.name ?? 'a print'} used of ${namesText(labels(print.spools))} is unknown, ` +
        `so new plates can’t use ${them} yet. Weigh ${them}, or enter the grams.`,
    );
  }

  for (const print of unknownSpool) {
    sentences.push(unknownSpoolSentence(print));
  }

  return sentences;
}

function runningSentence(print: InTheWay, offlineSince: number | null): string {
  const when = offlineSince
    ? `running at ${formatTime(new Date(offlineSince).toISOString())}`
    : 'running now';
  const start = `The print ${when} uses`;
  const names = labels(print.spools);

  if (print.has_unknown_spool) {
    const slot = print.unknown_slot;
    const place = slot
      ? `, or a spool that may be in ${slot.channel === null ? 'the spool holder' : `slot ${slot.channel}`},`
      : '';

    return (
      `${start} ${namesText([...names, 'an unknown spool'])}. New plates can’t use ` +
      `${namesText(names)}${place} until you confirm the print with the grams of each, or weigh ` +
      `them after the print.`
    );
  }

  const [they, them] = names.length === 1 ? ['it', 'it'] : ['they', 'them'];

  return (
    `${start} ${namesText(names)}. How much is unknown, so ${they} may hold less, and new plates ` +
    `can’t use ${them} yet. Weigh ${them} after the print, or confirm the print.`
  );
}

function endedSentence(prints: readonly InTheWay[]): string {
  const names = [...new Set(prints.flatMap((print) => labels(print.spools)))];
  const them = names.length === 1 ? 'it' : 'them';

  return (
    `The last print used ${namesText(names)} and isn’t confirmed. How much is unknown, so new ` +
    `plates can’t use ${them} yet. Weigh ${them}, or confirm the print.`
  );
}

function unknownSpoolSentence(print: InTheWay): string {
  const names = labels(print.may_use);
  const what = names.length > 3 ? `${names.length} spools` : namesText(names);
  const them = names.length === 1 ? 'it' : 'them';

  return (
    `Filamentry doesn’t know which spool ${print.name ?? 'a print'} uses. New plates can’t use ` +
    `${what} until you weigh ${them}, or choose the spool.`
  );
}
