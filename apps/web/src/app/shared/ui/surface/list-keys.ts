/** Lower case without accents, so that "Crème" is found with "creme". */
export function plainText(text: string): string {
  return text
    .normalize('NFD')
    .replace(/\p{Diacritic}/gu, '')
    .toLowerCase()
    .trim();
}

export interface KeyPress {
  key: string;
  ctrlKey?: boolean;
  altKey?: boolean;
  metaKey?: boolean;
}

/**
 * The keys every menu and list has in common (P2.12): Down and Up go round at the end, Home and
 * End, and a letter for the next item that starts with it. Null when the key does nothing here.
 */
export function nextIndex(
  press: KeyPress,
  current: number,
  labels: readonly string[],
): number | null {
  const count = labels.length;

  if (!count || press.ctrlKey || press.altKey || press.metaKey) {
    return null;
  }

  switch (press.key) {
    case 'ArrowDown':
      return (current + 1) % count;

    case 'ArrowUp':
      return current <= 0 ? count - 1 : current - 1;

    case 'Home':
      return 0;

    case 'End':
      return count - 1;

    default:
      return nextStartingWith(press.key, current, labels);
  }
}

function nextStartingWith(key: string, current: number, labels: readonly string[]): number | null {
  const letter = plainText(key);

  if ([...key].length !== 1 || !letter) {
    return null;
  }

  for (let step = 1; step <= labels.length; step += 1) {
    const index = (current + step) % labels.length;

    if (plainText(labels[index]).startsWith(letter)) {
      return index;
    }
  }

  return null;
}
