/*
 * The line under each row on the phone's lists (docs/design/D9.md, "Short lines on the phone").
 * The worst thing first, else the present value. A fact that isn't known gives no line, never a
 * line that says all is well.
 */
import type { components } from '../api/generated/api';
import type { ThemeChoice } from '../preferences/theme';
import type { DiskState } from './storage-status';
import { momentText, sizeText } from './words';

type Settings = components['schemas']['SettingsView'];

type HourLine = components['schemas']['HourLineBody'];

type Backups = components['schemas']['BackupsOut'];

type Health = components['schemas']['HealthOut'];

type AiStatus = components['schemas']['StatusOut'];

/** What the storage answers say; each part is missing until it is loaded. */
export interface StorageFacts {
  health?: Health;

  disk?: DiskState | null;

  backups?: Backups;
}

/** "07–08 and 18–23": whole hours without minutes. */
function spans(lines: readonly HourLine[]): string {
  const short = (time: string) => (time.endsWith(':00') ? time.slice(0, 2) : time);

  return lines.map(({ start, end }) => `${short(start)}–${short(end)}`).join(' and ');
}

export function hoursLine(settings: Settings): string {
  if (settings.weekday_hours?.length) {
    return `Swaps on weekdays ${spans(settings.weekday_hours)}`;
  }

  if (settings.weekend_hours?.length) {
    return `Swaps on weekends ${spans(settings.weekend_hours)}`;
  }

  return 'Swap hours not set';
}

export function filamentLine(settings: Settings): string {
  return `${Number(settings.extra_percent)} % and ${Number(settings.extra_g)} g spare`;
}

export function printerLine(
  source: components['schemas']['PrinterSource'],
  pausedUntil: string | null,
): string {
  if (source === 'off') {
    return 'Off';
  }

  if (pausedUntil) {
    return `Paused until ${pausedUntil}`;
  }

  return source === 'demo' ? 'Recorded demo' : 'Centauri Carbon 2';
}

export const THEME_LINES: Record<ThemeChoice, string> = {
  system: 'Same as device',
  light: 'Light',
  dark: 'Dark',
};

export function passwordLine(
  authEnabled: boolean | undefined,
  others: number | null | undefined,
): string {
  if (authEnabled === false) {
    return 'Sign-in is off';
  }

  if (others === null || others === undefined) {
    return '';
  }

  return others === 0 ? '1 device signed in' : `${others + 1} devices signed in`;
}

/** What is wrong with the server or its backups, the worst thing only. Null: nothing is known to be. */
export function storageProblemLine({ health, disk, backups }: StorageFacts): string | null {
  if (health?.worker.state === 'stopped') {
    return health.worker.not_done.includes('printer')
      ? 'Nobody watches the printer'
      : 'Background work stopped';
  }

  if (disk && !disk.can_reach_files) {
    return 'Your files can’t be reached';
  }

  if (disk && !disk.can_save) {
    return 'Nothing can be saved';
  }

  // Every backup is refused until then.
  if (backups?.is_restore_halfway) {
    return 'A restore was stopped halfway';
  }

  if (backups?.last_try?.state === 'failed') {
    return 'Last backup failed';
  }

  if (backups && !backups.can_read_folder) {
    return 'Backups can’t be read';
  }

  // Demo models alone don't ask for a backup.
  if (backups && !backups.last_good && backups.own_models_since > 0) {
    return 'No backup yet';
  }

  if (disk?.is_low && disk.free_bytes !== null) {
    return `${sizeText(disk.free_bytes)} left`;
  }

  return null;
}

/** "Last backup today at 03:00"; empty without a good backup or without its time. */
export function lastBackupLine(backups: Backups | undefined, nowMs: number): string {
  const at = backups?.last_good?.at;

  return at ? `Last backup ${momentText(at, nowMs, ' at ')}` : '';
}

export function offlineFoldersLine(health: Health | undefined): string | null {
  const count = health?.offline_folders.length ?? 0;

  if (count === 0) {
    return null;
  }

  return count === 1 ? '1 folder offline' : `${count} folders offline`;
}

export function aiStatusLine(status: AiStatus | undefined): string {
  switch (status?.state) {
    case 'ready':
      return `${status.name}, answering`;
    case 'switched_off':
      return 'Off';
    case 'unreachable':
    case 'refused':
    case 'not_configured':
      return 'AI doesn’t answer';
    default:
      return '';
  }
}
