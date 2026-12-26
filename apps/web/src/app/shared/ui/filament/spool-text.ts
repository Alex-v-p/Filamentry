/** The words that stand beside the spool picture. */
import { toThousandths } from '../../../core/format/decimal';
import { formatGramsAmount } from '../numbers/amounts';

export interface SpoolFacts {
  onSpoolGrams: string | null;
  /** `'0'` when nothing is reserved; null when it isn't known. */
  reservedGrams: string | null;
  colour: string | null;
}

/** `"584 g, 565 g reserved"`, `"Not weighed"`, with `"Colour unknown"` when that is so. */
export function spoolText({ onSpoolGrams, reservedGrams, colour }: SpoolFacts): string {
  const parts = [formatGramsAmount(onSpoolGrams) ?? 'Not weighed'];
  const reserved = toThousandths(reservedGrams);

  if (reserved === null) {
    parts.push('reserved unknown');
  } else if (reserved > 0n) {
    parts.push(`${formatGramsAmount(reservedGrams, 'reserved')} reserved`);
  }

  if (colour === null) {
    parts.push('Colour unknown');
  }

  return parts.join(', ');
}
