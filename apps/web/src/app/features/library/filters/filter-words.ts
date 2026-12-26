/** The fixed words of the filters (D1, board G33), and small helpers for counting in words. */

export const SOURCE_WORDS: Record<string, string> = {
  own_design: 'Own design',
  web_link: 'Web link',
  file_only: 'File only',
  unknown: 'Unknown',
};

export const LICENCE_WORDS: Record<string, string> = {
  own_work: 'Your own work',
  credit_maker: 'Credit the maker',
  not_for_sale: 'Not for sale',
  unknown: 'Unknown',
};

export const FIT_WORDS: Record<string, string> = {
  fits: 'A revision fits',
  poor_or_failed: 'Only poor or failed so far',
  not_checked: 'Not checked',
};

export const PRINTER_WORDS: Record<string, string> = {
  never: 'Not printed yet',
  unknown: 'Unknown',
};

export const PRINTED_WORDS: Record<string, string> = {
  '7': 'In the last 7 days',
  '30': 'In the last 30 days',
  older: 'Longer ago',
  never: 'Not printed yet',
};

export const RESULT_WORDS: Record<string, string> = {
  good: 'Good',
  partly_good: 'Partly good',
  failed: 'Failed',
  cancelled: 'Cancelled',
  unknown: 'Don’t know yet',
  never: 'Not printed yet',
};

export const ESTIMATE_WORDS: Record<string, string> = {
  slicer: 'From the slicer',
  entered: 'Entered by you',
  none: 'No estimate yet',
};

export const SIZE_WORDS: Record<string, string> = {
  s: 'Up to 50 mm',
  m: 'Over 50, up to 100 mm',
  l: 'Over 100 mm',
  unknown: 'Unknown',
};

export const PART_WORDS: Record<string, string> = {
  one: 'One part',
  several: 'Several parts',
};

/** `"1 model"`, `"2 models"`. */
export function modelCount(count: number): string {
  return count === 1 ? '1 model' : `${count} models`;
}

/** `"A"`, `"A and B"`, `"A, B and C"`. */
export function andList(items: readonly string[]): string {
  const last = items.at(-1) ?? '';

  return items.length < 2 ? last : `${items.slice(0, -1).join(', ')} and ${last}`;
}
