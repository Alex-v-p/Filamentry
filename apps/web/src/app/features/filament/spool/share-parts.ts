/** The share bar of one spool: what its plates should use, the extra, and what is free (H1). */
import { toThousandths } from '../../../core/format/decimal';
import { isLess, isPositive, takeGrams } from '../forms/preview-grams';
import { runningPrint, SpoolPageData } from '../forms/plan-words';
import { roundedGrams } from '../text/amount-text';

export interface SharePart {
  kind: 'use' | 'extra' | 'free';

  /** As wide as this many grams, in thousandths. */
  width: number;

  grams: string;

  words: string;
}

export interface ShareBar {
  parts: SharePart[];

  sentence: string | null;
}

/** Null where the design leaves the bar out: no reservations, or the free grams can't be told. */
export function shareBar(page: SpoolPageData): ShareBar | null {
  const { amount } = page;
  const { reserved_g: reserved, expected_left_g: expectedLeft, net_g: net } = amount;

  const isTold = amount.free_unknown_until === null && expectedLeft !== null && net !== null;

  if (!isTold || !isPositive(reserved) || amount.certainty === 'probably_empty') {
    return null;
  }

  // The server's expected left is the amount less the estimates of the prints that count.
  const use = takeGrams(net, expectedLeft)!;
  const extra = takeGrams(reserved, use)!;
  const isShort = isLess(net, reserved);
  const free = amount.free_g;

  const parts: SharePart[] = [
    part('use', use, roundedGrams(use, 'estimate'), 'the plates should use'),
    part('extra', extra, roundedGrams(extra, 'reserved'), 'extra held in case they use more'),
  ];

  if (!isShort && free !== null) {
    parts.push(part('free', free, roundedGrams(free, 'free'), 'free'));
  }

  return {
    parts: parts.filter((one) => one.width > 0),
    sentence: isShort ? null : sentence(page, extra),
  };
}

function part(kind: SharePart['kind'], grams: string, text: string, words: string): SharePart {
  return { kind, width: Math.max(0, Number(toThousandths(grams) ?? 0n)), grams: text, words };
}

function sentence(page: SpoolPageData, extra: string): string {
  const { expected_left_g: expected, free_g: free } = page.amount;

  if (expected === null || free === null) {
    return '';
  }

  const print = runningPrint(page);
  const less = print ? `, less what ${print} uses now` : '';
  const left = roundedGrams(expected, 'estimate');

  return (
    `You should end up with about ${left}${less}: the ${roundedGrams(free, 'free')} that is ` +
    `free, plus the ${roundedGrams(extra, 'reserved')} extra if the prints don’t need it. ` +
    'The extra comes back when you confirm each print.'
  );
}
