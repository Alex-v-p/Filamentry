import { toThousandths } from '../../../core/format/decimal';
import { formatGramsAmount } from './amounts';

/** How sure a number is. These words are the only ones used (docs/design/D0.md, "Words"). */
export type Certainty = 'measured' | 'estimated' | 'entered' | 'history';

export const CERTAINTY_WORDS: Record<Certainty, string> = {
  measured: 'Measured',
  estimated: 'Estimated',
  entered: 'Entered by you',
  history: 'From earlier prints',
};

/**
 * An upper limit in decimal grams, such as a spool before its reservations: `"At most 192 g"`.
 * Below zero it is "Probably empty", which is no limit and takes no "At most".
 */
export function atMostAmount(grams: string | null | undefined): string | null {
  const amount = formatGramsAmount(grams);
  const isBelowZero = (toThousandths(grams) ?? 0n) < 0n;

  return amount === null || isBelowZero ? amount : `At most ${amount}`;
}

/** `"From 3 earlier prints"` */
export function earlierPrintsCaption(prints: number): string {
  return `From ${prints} earlier ${prints === 1 ? 'print' : 'prints'}`;
}

/** An average of earlier prints is never exact: `"About 13 g"`. */
export function aboutAmount(amount: string | null): string | null {
  return amount === null ? null : `About ${amount}`;
}
