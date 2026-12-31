/** The contents of the shortcuts dialog, board P14. */
export interface ShortcutRow {
  label: string;

  keys: readonly string[];

  /** Pressed one after the other instead of together. */
  inOrder?: boolean;
}

export interface ShortcutGroup {
  title: string;

  rows: readonly ShortcutRow[];
}

export const SHORTCUT_GROUPS: readonly ShortcutGroup[] = [
  {
    title: 'Go to',
    rows: [
      { label: 'Library', keys: ['g', 'l'], inOrder: true },
      { label: 'Filament', keys: ['g', 'f'], inOrder: true },
      { label: 'Planner', keys: ['g', 'p'], inOrder: true },
      { label: 'Printer', keys: ['g', 'r'], inOrder: true },
    ],
  },
  {
    title: 'Anywhere',
    rows: [
      { label: 'Search or ask', keys: ['/'] },
      { label: 'This list', keys: ['?'] },
      { label: 'Close what is open', keys: ['Esc'] },
      { label: 'Next control', keys: ['Tab'] },
    ],
  },
  {
    title: 'In a list',
    rows: [
      { label: 'Next, previous tick box', keys: ['Tab'] },
      { label: 'Tick a row', keys: ['Space'] },
      { label: 'Tick up to here', keys: ['Shift', 'Space'] },
    ],
  },
  {
    title: 'In a menu',
    rows: [
      { label: 'Move', keys: ['↑', '↓'] },
      { label: 'Choose', keys: ['Enter'] },
    ],
  },
];
