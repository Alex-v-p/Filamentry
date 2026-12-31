/** "Prints to confirm": why a print needs a number, and what accepting does (J15.18, J15.31). */
import type { components } from '../../../core/api/generated/api';
import { toThousandths } from '../../../core/format/decimal';
import { formatGramsAmount } from '../../../shared/ui/numbers/amounts';

type Schemas = components['schemas'];

export type Waiting = Schemas['WaitingPrint'];

export type Reason = Schemas['NeedsNumber'];

type SpoolGrams = Schemas['SpoolGrams'];

const REASONS: Record<Exclude<Reason, 'more_than_left' | 'spool_still_open'>, string> = {
  result_not_known: 'Result not known yet',
  still_printing: 'Still printing',
  same_print: 'Maybe the same as another print',
  merged: 'Merged, confirm it once more',
  part_not_recognised: 'A part isn’t recognised',
  spool_unknown: 'Spool unknown',
  spool_changed: 'Spool changed during the print',
  weighed_in_between: 'Weighed in between',
  no_estimate: 'No estimate',
  estimate_old: 'The estimate is old',
  estimate_not_confirmed: 'The estimate isn’t confirmed',
  not_confirmed: 'Not confirmed yet',
};

export function grams(value: string | null | undefined): string {
  return formatGramsAmount(value, 'used') ?? 'Unknown';
}

export function reasonText(reason: Reason, print: Waiting): string {
  if (reason === 'more_than_left') {
    const over = print.lines.find(
      (line) => (toThousandths(line.suggested_g) ?? 0n) > (toThousandths(line.before_g) ?? 0n),
    );
    const spool = (over ?? print.lines[0])?.spool?.label ?? 'the spool';

    return `More than ${spool} should hold`;
  }

  if (reason === 'spool_still_open') {
    const done = print.lines.flatMap((line) => {
      const saved = print.attempt.usage_lines.find(
        (one) => one.spool_id === line.spool?.spool_id && one.grams !== null,
      );

      return saved ? [`${line.spool!.label} is done, ${grams(saved.grams)}`] : [];
    });

    return done.join('. ') || 'A spool is still open';
  }

  return REASONS[reason];
}

/** The button of a row in the second group. */
export function asksForGrams(reason: Reason): boolean {
  const withoutGrams: Reason[] = [
    'result_not_known',
    'same_print',
    'merged',
    'part_not_recognised',
    'not_confirmed',
  ];

  return !withoutGrams.includes(reason);
}

function joined(parts: string[]): string {
  return parts.length < 2 ? parts.join('') : `${parts.slice(0, -1).join(', ')} and ${parts.at(-1)}`;
}

/** The line under "With an estimate": only what really comes off, and what is released. */
export function acceptSentence(
  takes: readonly SpoolGrams[],
  alreadyWeighed: readonly Schemas['filamentry__printer__result_contracts__SpoolRef'][],
  releases: readonly SpoolGrams[],
): string {
  const sentences: string[] = [];

  if (takes.length) {
    const amounts = takes.map((one) => `${grams(one.grams)} off ${one.spool.label}`);

    sentences.push(`Takes ${joined(amounts)}.`);
  }

  if (alreadyWeighed.length) {
    const names = joined(alreadyWeighed.map((spool) => spool.label));
    const verb = alreadyWeighed.length === 1 ? 'was' : 'were';

    sentences.push(`${names} ${verb} weighed after it, nothing comes off.`);
  }

  if (releases.length) {
    const amounts = releases.map(
      (one) => `${formatGramsAmount(one.grams, 'reserved')} on ${one.spool.label}`,
    );

    sentences.push(`Releases ${joined(amounts)}.`);
  }

  return sentences.join(' ');
}

export function acceptWords(count: number): { button: string; title: string; go: string } {
  const button = `Accept all estimates (${count})`;

  if (count === 1) {
    return { button, title: 'Accept 1 estimate?', go: 'Accept it' };
  }

  const go = count === 2 ? 'Accept both' : `Accept all ${count}`;

  return { button, title: `Accept ${count} estimates?`, go };
}

export function wasteWarning(print: Waiting): string | null {
  const isMissing = print.lines.some((line) => line.waste_missing && line.origin === 'slicer');

  return isMissing ? 'Colour-change waste probably not included' : null;
}
