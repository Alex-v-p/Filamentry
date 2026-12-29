/** The rows of the folder picker: which are visible, and where the arrow keys go. */
import type { TreeEntry } from '../data/folder-types';

export interface TreeRow {
  entry: TreeEntry;
  level: number;
  isOpen: boolean;
}

export function visibleRows(
  children: ReadonlyMap<string, readonly TreeEntry[]>,
  open: ReadonlySet<string>,
  under = '',
  level = 1,
): TreeRow[] {
  return (children.get(under) ?? []).flatMap((entry) => {
    const isOpen = open.has(entry.path);
    const inside = isOpen ? visibleRows(children, open, entry.path, level + 1) : [];

    return [{ entry, level, isOpen }, ...inside];
  });
}

export type TreeMove =
  | { kind: 'focus'; index: number }
  | { kind: 'open' | 'close'; path: string }
  | { kind: 'choose'; path: string };

export function moveFor(key: string, rows: readonly TreeRow[], index: number): TreeMove | null {
  const row = rows[index];

  if (!row) {
    return null;
  }

  switch (key) {
    case 'ArrowDown':
      return { kind: 'focus', index: Math.min(index + 1, rows.length - 1) };
    case 'ArrowUp':
      return { kind: 'focus', index: Math.max(index - 1, 0) };
    case 'ArrowRight':
      if (!row.entry.has_subfolders) {
        return null;
      }

      return row.isOpen
        ? { kind: 'focus', index: index + 1 }
        : { kind: 'open', path: row.entry.path };
    case 'ArrowLeft': {
      if (row.isOpen) {
        return { kind: 'close', path: row.entry.path };
      }

      let parent = index - 1;

      while (parent >= 0 && rows[parent].level >= row.level) {
        parent -= 1;
      }

      return parent < 0 ? null : { kind: 'focus', index: parent };
    }
    case 'Enter':
    case ' ':
      return { kind: 'choose', path: row.entry.path };
    default:
      return null;
  }
}

/** A folder inside a watched one can't be watched again; one around a watched one can. */
export function isInside(path: string, watched: readonly string[]): boolean {
  return watched.some(
    (one) => path === one || (path !== '.' && (one === '.' || path.startsWith(`${one}/`))),
  );
}

export function watchedBelow(path: string, watched: readonly string[]): string[] {
  return watched.filter((one) => one !== path && (path === '.' || one.startsWith(`${path}/`)));
}
