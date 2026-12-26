let count = 0;

/** An id that is unique on the page, to tie labels, hints and errors to their field. */
export function nextId(prefix: string): string {
  count += 1;

  return `${prefix}-${count}`;
}
