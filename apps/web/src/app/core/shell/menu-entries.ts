/** The header menu and the phone's More list, in the order of docs/design/D0.md. */
import type { IconName } from '../../shared/ui/icon/icons';

export interface MenuEntry {
  label: string;

  icon: IconName;

  path: string;

  showsArchivedCount?: boolean;
}

export const MENU_ENTRIES: readonly MenuEntry[] = [
  { label: 'Activity', icon: 'history', path: '/activity' },
  { label: 'Archived models', icon: 'folder', path: '/archived', showsArchivedCount: true },
  { label: 'AI', icon: 'ai', path: '/ai' },
  { label: 'Settings', icon: 'cog', path: '/settings' },
  { label: 'Storage and backup', icon: 'parts', path: '/storage' },
];
