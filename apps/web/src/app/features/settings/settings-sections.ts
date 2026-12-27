/** The sections of the settings, in the order of docs/design/D9.md (F15 and F28). */
import type { IconName } from '../../shared/ui/icon/icons';

export interface SettingsSection {
  /** Also the fragment of its address and the id of its title. */
  id: string;

  label: string;

  icon: IconName;

  path: string;
}

export const SETTINGS_SECTIONS: readonly SettingsSection[] = [
  { id: 'hours', label: 'Hours and planning', icon: 'clock', path: '/settings/planning' },
  { id: 'filament', label: 'Filament', icon: 'spool', path: '/settings/planning' },
  { id: 'printer', label: 'Printer', icon: 'printer', path: '/settings/printer' },
  { id: 'folders', label: 'Folders', icon: 'folder', path: '/settings/general' },
  { id: 'alerts', label: 'Alerts', icon: 'bell', path: '/settings/general' },
  { id: 'ai', label: 'AI', icon: 'ai', path: '/settings/general' },
  { id: 'appearance', label: 'Appearance', icon: 'moon', path: '/settings/general' },
  { id: 'password', label: 'Password', icon: 'lock', path: '/settings/general' },
  { id: 'demo', label: 'Demo data', icon: 'lib', path: '/settings/general' },
];
