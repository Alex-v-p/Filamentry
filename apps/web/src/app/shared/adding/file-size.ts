const UNITS = ['B', 'kB', 'MB', 'GB'];

/** `"412 kB"`, `"1.4 GB"`; "Unknown" without a number. */
export function formatFileSize(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined) {
    return 'Unknown';
  }

  let amount = bytes;
  let unit = 0;

  while (amount >= 1000 && unit < UNITS.length - 1) {
    amount /= 1000;
    unit++;
  }

  const rounded = amount < 10 && unit > 0 ? Math.round(amount * 10) / 10 : Math.round(amount);

  return `${rounded} ${UNITS[unit]}`;
}
