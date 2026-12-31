/** "Result and parts follow each other" (D6, "Result form"). */
import type { Choice } from './answers';

export interface PartCount {
  id: string;

  copies: number;
}

/** How many copies of each part are good; null: not answered. */
export type Goods = Record<string, number | null>;

/**
 * The answers per part that a chosen result brings. Good makes everything good, Failed and
 * Cancelled everything failed, "Don't know yet" empties them all. Partly good leaves them.
 */
export function goodsForResult(
  result: Choice | null,
  parts: readonly PartCount[],
  current: Goods,
): Goods {
  const goods: Goods = {};

  for (const part of parts) {
    switch (result) {
      case 'good':
        goods[part.id] = part.copies;
        break;
      case 'failed':
      case 'cancelled':
        goods[part.id] = 0;
        break;
      case 'partly_good':
        goods[part.id] = current[part.id] ?? null;
        break;
      default:
        goods[part.id] = null;
    }
  }

  return goods;
}

/**
 * The result after a part was answered. All good is Good, some is Partly good, none is Failed.
 * Cancelled stays Cancelled, also with a good part. While a part is unanswered the result stays,
 * and so does "Don't know yet".
 */
export function resultAfterPart(
  result: Choice | null,
  parts: readonly PartCount[],
  goods: Goods,
): Choice | null {
  const isAnswered = parts.every((part) => goods[part.id] !== null && goods[part.id] !== undefined);

  if (result === 'cancelled' || !isAnswered) {
    return result;
  }

  if (parts.every((part) => goods[part.id] === part.copies)) {
    return 'good';
  }

  return parts.every((part) => goods[part.id] === 0) ? 'failed' : 'partly_good';
}

/** Counts may be unknown. Only impossible quantities prevent saving. */
export function partsProblem(
  _result: Choice | null,
  parts: readonly PartCount[],
  goods: Goods,
): string | null {
  for (const part of parts) {
    const good = goods[part.id];
    if (good != null && (!Number.isInteger(good) || good < 0 || good > part.copies)) {
      return `Enter 0 to ${part.copies} good pieces, or leave it blank.`;
    }
  }
  return null;
}
