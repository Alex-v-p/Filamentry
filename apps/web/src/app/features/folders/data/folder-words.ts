/** The words for the codes of watched folders. */
import type { StatusKind } from '../../../shared/ui/feedback';
import type { IconName } from '../../../shared/ui/icon/icons';
import { pastMoment } from '../../library/tiles/tile-dates';
import type {
  CheckInterval,
  FileRole,
  Folder,
  FolderQuestion,
  FolderState,
  Group,
  GroupStanding,
  LeftOutFile,
  TreeEntry,
} from './folder-types';

export interface FolderStatusWords {
  word: string;
  kind: StatusKind;
  icon: IconName;
}

const STATES: Record<FolderState, FolderStatusWords> = {
  first_look: { word: 'First look waits', kind: 'warn', icon: 'q' },
  available: { word: 'Watching', kind: 'ok', icon: 'check' },
  checking: { word: 'Checking', kind: 'none', icon: 'clock' },
  paused: { word: 'Paused', kind: 'none', icon: 'info' },
  offline: { word: 'Offline', kind: 'warn', icon: 'warn' },
  empty: { word: 'Looks empty', kind: 'warn', icon: 'warn' },
  other_disk: { word: 'On another disk', kind: 'warn', icon: 'warn' },
  part_offline: { word: 'Part of it is offline', kind: 'warn', icon: 'warn' },
  part_other_disk: { word: 'Part of it is on another disk', kind: 'warn', icon: 'warn' },
};

export function folderStatus(state: FolderState): FolderStatusWords {
  return STATES[state];
}

export const INTERVAL_WORDS: Record<CheckInterval, string> = {
  '10m': 'Every 10 minutes',
  '30m': 'Every 30 minutes',
  '1h': 'Every hour',
  '1d': 'Once a day, at 03:00',
};

export const INTERVALS = Object.keys(INTERVAL_WORDS) as CheckInterval[];

export const ROLE_WORDS: Record<FileRole, string> = {
  part: 'A part of this model',
  revision: 'A new version of a part',
  revision_in_use: 'A new version of a part, the one you use',
  plates: 'Plates of this model',
  figures: 'Grams and time for a plate',
  goes_along: 'Only goes along',
  separate: 'A separate model',
  leave_out: 'Leave it out',
};

export const STANDING_WORDS: Record<GroupStanding, string> = {
  ready: 'Ready',
  needs_you: 'Needs you',
  left_out: 'Left out',
  already_here: 'Already in your library',
  unsure: 'Files without a shared name',
};

/** The codes of `groups.py`: why the owner has to look at a group. */
const REASON_WORDS: Record<string, string> = {
  several_shapes: 'It isn’t clear what the files are to each other.',
  parts: 'It has several parts. Check them after adding, in All imports.',
  not_read: 'A file couldn’t be read.',
  which_revision: 'It isn’t clear which version you use.',
  which_figures: 'It isn’t clear which plate the grams and time are for.',
  no_model: 'There is no model file in it.',
  known_model: 'It looks like a model you have.',
};

export function reasonsOf(group: Group): string[] {
  if (group.standing !== 'needs_you') {
    return [];
  }

  return group.reasons.flatMap((code) => REASON_WORDS[code] ?? []);
}

/** Null: it couldn't be counted, which isn't the same as empty. */
export function fileCount(entry: TreeEntry): string {
  if (entry.readable_files === null) {
    return 'Not counted';
  }

  return entry.readable_files === 1 ? '1 file' : `${entry.readable_files} files`;
}

const LEFT_OUT_WORDS: Record<LeftOutFile['reason'], string> = {
  left_out: 'You left it out',
  unticked: 'You unticked it',
  discarded: 'You discarded it',
  cancelled: 'You cancelled it',
  forgotten: 'You chose to forget it',
  ignored: 'You ignored the change',
  waited_90_days: 'It waited 90 days',
  turned_down: 'It was turned down',
  too_big: 'It is too big',
};

export function leftOutWords(reason: LeftOutFile['reason']): string {
  return LEFT_OUT_WORDS[reason];
}

export function checkedWords(folder: Folder): string {
  const when = folder.last_good_check_at ? pastMoment(folder.last_good_check_at, Date.now()) : null;

  return when ? `Last full check: ${when}` : 'Not checked yet';
}

export interface QuestionWords {
  heading: string;
  body: string;
  /** The button that says yes; null when only "Try again" can help. */
  yes: { label: string; answer: 'use_this_disk' | 'really_empty' | 'gone_for_good' } | null;
}

export function questionWords(folder: Folder, question: FolderQuestion): QuestionWords {
  const name = question.subfolder ?? folder.name;
  const rest = question.subfolder ? `The rest of ${folder.name} is checked as usual. ` : '';

  switch (question.kind) {
    case 'other_disk':
      return {
        heading: `${name} is on another disk now`,
        body: `It isn’t the disk of the last good check. Is this the right one? Until you say so, no file is read, marked missing or changed.`,
        yes: { label: 'Yes, use this folder', answer: 'use_this_disk' },
      };
    case 'empty':
      return {
        heading: `${name} looks empty`,
        body: `${rest}Nothing was removed and nothing is marked missing.`,
        yes: { label: 'It really is empty', answer: 'really_empty' },
      };
    case 'gone':
      return {
        heading: `${name} isn’t there any more`,
        body: `${rest}Nothing is marked missing until you say so.`,
        yes: { label: 'Yes, it’s gone', answer: 'gone_for_good' },
      };
    case 'unreachable':
      return {
        heading: `${name} can’t be reached`,
        body: `${rest}Nothing was removed and nothing is marked missing.`,
        yes: null,
      };
  }
}
