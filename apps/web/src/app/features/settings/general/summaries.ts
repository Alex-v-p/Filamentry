/*
 * What the settings say about folders and alerts, which have pages of their own
 * (docs/design/D9.md, F22, F23.12 and "Short lines on the phone").
 */
import type { components } from '../../../core/api/generated/api';
import { momentWords } from './when-words';

export type Folder = components['schemas']['FolderOut'];

export type Kind = components['schemas']['KindChoiceView'];

/** The names on the alerts page (D7, "Kinds"). */
const KIND_NAMES: Record<components['schemas']['AlertKind'], string> = {
  possible_problem: 'Possible problem on camera',
  printer_failure: 'Failure reported by the printer',
  needs_attention: 'Printer needs you',
  temperature: 'Unusual temperature',
  camera: 'Camera lost or back',
  status: 'Printer status lost or back',
  hours: 'Finish outside your hours',
  filament: 'Filament for the plan',
  ended: 'Print ended',
  folders: 'Folder out of reach',
};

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

export function alertsText(kinds: readonly Kind[], nowMs: number): string {
  const muted = kinds.filter((kind) => kind.muted);

  if (muted.length === 0) {
    return 'All kinds are on. They appear only in Filamentry.';
  }

  if (muted.length === kinds.length) {
    return 'All alerts are off.';
  }

  if (muted.length > 1) {
    return `${kinds.length - muted.length} of ${kinds.length} kinds are on. ${muted.length} are muted.`;
  }

  const [only] = muted;
  const until = only.muted_until ? ` until ${momentWords(only.muted_until, nowMs)}` : '';

  return `“${KIND_NAMES[only.kind]}” is muted${until}. The other kinds are on.`;
}

export function alertsLine(kinds: readonly Kind[]): string {
  const muted = kinds.filter((kind) => kind.muted).length;

  if (muted === 0) {
    return 'All kinds on';
  }

  return muted === kinds.length ? 'All alerts off' : `${muted} muted`;
}
