/*
 * What the settings say about folders and alerts, which have pages of their own
 * (docs/design/D9.md, F22, F23.12 and "Short lines on the phone").
 */
import type { components } from '../../../core/api/generated/api';
import { localDay } from '../../../core/format/instant';
import type { Watched } from '../../alerts/data/alert-types';
import { alertKindCount, kindsWords } from '../../alerts/text/alert-text';

export type Folder = components['schemas']['FolderOut'];

/** Files out of reach, whole or in part: the same rule as the offline folders on Storage. */
const OFFLINE_STATES: readonly Folder['state'][] = ['offline', 'empty', 'part_offline'];

export function foldersLine(folders: readonly Folder[]): string {
  if (folders.length === 0) {
    return 'No watched folder';
  }

  const count = (number: number) => (number === 1 ? '1 folder' : `${number} folders`);
  const offline = folders.filter((folder) => OFFLINE_STATES.includes(folder.state)).length;

  // The worst thing first (D9, "Short lines on the phone").
  return offline > 0 ? `${count(offline)} offline` : count(folders.length);
}

export function alertsText(watched: Watched, nowMs: number): string {
  const { on, cameraOff } = alertKindCount(watched);

  if (watched.kinds === 0) {
    return 'Alert kinds are unknown.';
  }

  if (on === watched.kinds) {
    return 'All kinds are on. They appear only in Filamentry.';
  }

  if (on === 0 && !cameraOff) {
    return 'All alerts are off.';
  }

  const today = localDay(new Date(nowMs).toISOString()) ?? undefined;
  const { title, lines } = kindsWords(watched, today);

  if (watched.muted.length === 1 && !cameraOff) {
    return lines.join(' ') + ' The other kinds are on.';
  }

  return [`${title}.`, ...lines].join(' ');
}

export function alertsLine(watched: Watched): string {
  const { on, cameraOff } = alertKindCount(watched);

  if (watched.kinds === 0) {
    return '';
  }

  if (on === watched.kinds) {
    return 'All kinds on';
  }

  if (cameraOff) {
    return kindsWords(watched).title;
  }

  return on === 0 ? 'All alerts off' : `${watched.muted.length} muted`;
}
