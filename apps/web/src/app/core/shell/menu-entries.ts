/** The header menu and the phone's More list, in the order of docs/design/D0.md. */
import type { IconName } from '../../shared/ui/icon/icons';

import { BUILT_PAGES } from './built-pages';

export interface ShellMenuEntry {
  label: string;

  icon: IconName;

  /** Where the More page has another icon than the menu. */
  pageIcon?: IconName;

  path: string;

  /** The line under the row on the More page, where it doesn't follow from a fact. */
  hint?: string;

  showsArchivedCount?: boolean;
}

export const MENU_ENTRIES: readonly ShellMenuEntry[] = [
  {
    label: 'Activity',
    icon: 'history',
    path: '/activity',
    hint: 'What changed, when and by whom',
  },
  {
    label: 'Archived models',
    icon: 'folder',
    path: '/archive',
    hint: 'Models you put away',
    showsArchivedCount: true,
  },
  ...(BUILT_PAGES.ai ? [{ label: 'AI', icon: 'ai', path: '/ai' } as const] : []),
  { label: 'Settings', icon: 'cog', path: '/settings', hint: 'Hours, filament, printer, alerts' },
  { label: 'Storage and backup', icon: 'parts', pageIcon: 'drive', path: '/storage' },
];
