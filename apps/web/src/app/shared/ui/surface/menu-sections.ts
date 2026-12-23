import { MenuEntry, MenuItem } from './menu-types';

export interface MenuRow {
  item: MenuItem;
  /** Among the items only, without titles and separators. */
  position: number;
  isFirstFocus: boolean;
  hint: string | undefined;
  hintId: string;
  /** The element that says why the item can't be used. */
  reasonId: string | null;
}

export interface MenuItemsSection {
  kind: 'items';
  title: string | null;
  titleId: string;
  rows: MenuRow[];
}

export type MenuSection = MenuItemsSection | { kind: 'separator' };

/** Puts the items under their group title, so that a screen reader says which choice is about what. */
export function menuSections(entries: readonly MenuEntry[], id: string): readonly MenuSection[] {
  const sections: MenuSection[] = [];
  const firstFocus = Math.max(
    0,
    entries.filter(isItem).findIndex((item) => item.chosen),
  );
  let section: MenuItemsSection | null = null;
  let position = 0;

  const startSection = (title: string | null, index: number): MenuItemsSection => {
    const started: MenuItemsSection = {
      kind: 'items',
      title,
      titleId: `${id}-group-${index}`,
      rows: [],
    };

    sections.push(started);

    return started;
  };

  entries.forEach((entry, index) => {
    if (entry === 'separator') {
      sections.push({ kind: 'separator' });
      section = null;
      return;
    }

    if (!isItem(entry)) {
      section = startSection(entry.group, index);
      return;
    }

    section ??= startSection(null, index);

    const hintId = `${id}-hint-${index}`;

    section.rows.push({
      item: entry,
      position,
      isFirstFocus: position === firstFocus,
      hint: typeof entry.unavailable === 'string' ? entry.unavailable : entry.hint,
      hintId,
      reasonId: reasonId(entry, hintId, section),
    });

    position += 1;
  });

  return sections;
}

function isItem(entry: MenuEntry): entry is MenuItem {
  return entry !== 'separator' && !('group' in entry);
}

/** The item's own second line, or the group title. */
function reasonId(item: MenuItem, hintId: string, section: MenuItemsSection): string | null {
  if (!item.unavailable) {
    return null;
  }

  if (item.unavailable === true) {
    return section.title === null ? null : section.titleId;
  }

  return hintId;
}
