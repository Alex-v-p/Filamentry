/*
 * Everything the page says about backups and restores, made from the server's facts
 * (docs/design/D9.md, "Backup"). What isn't known is called unknown, and never reads as fine.
 */
import type { components } from '../../core/api/generated/api';
import { formatTime, joinDayAndTime, localDay, parseInstant } from '../../core/format/instant';
import { dateWords, daysAgo, momentText, sizeText } from '../../core/status/words';
import type { NoteKind } from '../../shared/ui/feedback';
import type { IconName } from '../../shared/ui/icon/icons';

export type Backups = components['schemas']['BackupsOut'];

export type BackupChoice = components['schemas']['BackupChoiceOut'];

export type UsageRow = components['schemas']['UsageRow'];

/** A note older than this is amber: more than 7 × 24 hours. */
const OLD_AFTER_MS = 7 * 24 * 60 * 60 * 1000;

/** How long the page says that it was restored. */
const RESTORED_SHOWN_MS = 7 * 24 * 60 * 60 * 1000;

export interface BackupNote {
  kind: NoteKind;

  icon: IconName;

  heading: string;

  body: string;

  offersHowTo: boolean;
}

const BACKUP_PROBLEMS: Record<components['schemas']['BackupProblem'], string> = {
  no_room: 'The backup disk was full.',
  file_missing: 'A file in it was missing.',
  file_damaged: 'A file in it was damaged.',
  database_copy: 'The database couldn’t be copied.',
  file_copy: 'The files couldn’t be copied.',
  stopped: 'It was stopped.',
  no_folder: 'The folder for it couldn’t be made.',
  restore_halfway: 'A restore was stopped halfway.',
  cut_off: 'It didn’t finish.',
};

const RESTORE_PROBLEMS: Record<components['schemas']['RestoreProblem'], string> = {
  not_finished_backup: 'That backup isn’t finished.',
  file_damaged: 'One file in that backup is damaged.',
  newer_version: 'This backup is from a newer version. Update Filamentry first.',
  no_room: 'There wasn’t room for both on the disk.',
  database: 'The database of that backup couldn’t be put back.',
  file_copy: 'The files couldn’t be copied.',
  did_not_start: 'Filamentry didn’t start with it.',
  stopped: 'It was stopped.',
};

/** The one note about backups, the worst thing only. Null: there is nothing to say yet. */
export function backupNote(backups: Backups, nowMs: number): BackupNote | null {
  if (backups.is_restore_halfway) {
    return {
      kind: 'bad',
      icon: 'x',
      heading: 'A restore was stopped halfway',
      body:
        'The data you had is still there. Run ./scripts/restore on the server: it asks whether ' +
        'to finish or to go back. Until then no backup can be made.',
      offersHowTo: false,
    };
  }

  if (backups.last_try?.state === 'failed') {
    return failedNote(backups.last_try, backups, nowMs);
  }

  if (!backups.can_read_folder) {
    return {
      kind: 'warn',
      icon: 'warn',
      heading: 'Whether there is a backup is unknown',
      body: 'Filamentry can’t read the folder for backups on this server.',
      offersHowTo: false,
    };
  }

  const good = backups.last_good;

  if (!good) {
    // Demo models alone don't ask for a backup.
    return backups.own_models_since > 0 ? neverBackedUp(backups, nowMs) : null;
  }

  const madeAt = parseInstant(good.at);

  if (good.at === null || madeAt === null) {
    return {
      kind: 'warn',
      icon: 'warn',
      heading: 'When the last backup was made is unknown',
      body: '',
      offersHowTo: true,
    };
  }

  if (nowMs - madeAt > OLD_AFTER_MS) {
    return {
      kind: 'warn',
      icon: 'clock',
      heading: `Last backup ${daysAgo(good.at, nowMs)} days ago`,
      body: addedSince(backups.own_models_since),
      offersHowTo: true,
    };
  }

  const size =
    good.size_bytes === null ? 'Its size is unknown. It holds' : `${sizeText(good.size_bytes)}:`;

  return {
    kind: 'ok',
    icon: 'check',
    heading: `Last backup ${momentText(good.at, nowMs, ' at ')}`,
    body:
      `${size} your files, photos, pictures with alerts, and the database with your settings. ` +
      'What changed since then isn’t in it yet. Left out: previews and cache, which can be ' +
      'made again, and the installation settings.',
    offersHowTo: false,
  };
}

/** Without a good backup that counts, and with something of your own to lose. */
function neverBackedUp(backups: Backups, nowMs: number): BackupNote {
  const { none_since_restore_at: restoredAt, other_data_count: others } = backups;

  if (restoredAt) {
    return {
      kind: 'warn',
      icon: 'warn',
      heading: `There is no backup since the restore of ${timeOrDate(restoredAt, nowMs)}`,
      body: 'If this disk breaks, everything since that restore is gone.',
      offersHowTo: true,
    };
  }

  let holdsOther = '';

  if (others > 0) {
    holdsOther =
      others === 1
        ? 'The backup on this server holds other data. '
        : `The ${others} backups on this server hold other data. `;
  }

  return {
    kind: 'warn',
    icon: 'warn',
    heading: others > 0 ? 'There is no backup of this data yet' : 'There is no backup yet',
    body:
      `If this disk breaks, your models and history are gone. ${holdsOther}` +
      'It takes about 10 minutes to set up.',
    offersHowTo: true,
  };
}

function failedNote(
  failed: components['schemas']['BackupOut'],
  backups: Backups,
  nowMs: number,
): BackupNote {
  const heading = failed.at
    ? `The backup of ${momentText(failed.at, nowMs)} failed`
    : 'The last backup failed';
  const reason = failed.problem ? BACKUP_PROBLEMS[failed.problem] : 'The reason isn’t known.';

  const body = `${reason} ${goodOneBefore(backups, nowMs)}`;

  return { kind: 'bad', icon: 'x', heading, body, offersHowTo: true };
}

/** What there is to go back to when the last try failed. */
function goodOneBefore(backups: Backups, nowMs: number): string {
  const { last_good: good, none_since_restore_at: restoredAt, other_data_count: others } = backups;

  if (!backups.can_read_folder) {
    return 'Whether there is a good one is unknown.';
  }

  if (good) {
    return good.at
      ? `The last good one is from ${momentText(good.at, nowMs)}.`
      : 'When the last good one was made is unknown.';
  }

  if (restoredAt) {
    return `There is no good backup since the restore of ${timeOrDate(restoredAt, nowMs)}.`;
  }

  return others > 0 ? 'There is no good backup of this data yet.' : 'There is no good backup yet.';
}

function addedSince(models: number): string {
  if (models === 0) {
    return 'Nothing was added since then.';
  }

  return `You added ${models} ${models === 1 ? 'model' : 'models'} since then.`;
}

/** The last column of a row that a backup holds. */
export function rowBackupText(row: UsageRow, backups: Backups, nowMs: number): string {
  const good = backups.last_good;

  if (!good) {
    if (!backups.can_read_folder) {
      return 'Unknown';
    }

    return 'Not in any backup yet';
  }

  const inBackup = good.at
    ? `In the backup of ${momentText(good.at, nowMs)}`
    : 'In a backup of unknown time';

  if (row.has_newer_changes === null) {
    return `${inBackup}, newer changes unknown`;
  }

  return row.has_newer_changes ? `${inBackup}, newer changes not yet` : inBackup;
}

/** "3 backups on this server take 1.5 GB, …"; empty without one. */
export function countLine(backups: Backups): string {
  const { good_count: count, good_size_bytes: bytes, other_data_count: others } = backups;

  if (count === 0) {
    return '';
  }

  const size = bytes === null ? 'an unknown amount of room' : sizeText(bytes);

  if (count === 1) {
    const line = `1 backup on this server takes ${size}, not counted above.`;

    return others === 1 ? `${line} It holds other data.` : line;
  }

  const counted = `${count} backups on this server take ${size}, not counted above.`;

  return `${counted} Filamentry never removes one.${othersText(others, count)}`;
}

/** Which of several backups hold other data. */
function othersText(others: number, count: number): string {
  if (others === 0) {
    return '';
  }

  if (others === count) {
    return ' They hold other data.';
  }

  return others === 1 ? ' 1 of them holds other data.' : ` ${others} of them hold other data.`;
}

/** "Restored from the backup of 15 January, 03:00", for 7 days; null otherwise. */
export function restoredHeading(backups: Backups, nowMs: number): string | null {
  const restore = backups.last_restore;
  const endedAt = parseInstant(restore?.ended_at);

  // It isn't final yet: the owner can still go back.
  if (backups.is_restore_halfway) {
    return null;
  }

  if (restore?.outcome !== 'restored' || endedAt === null || nowMs - endedAt > RESTORED_SHOWN_MS) {
    return null;
  }

  return restore.backup_at
    ? `Restored from the backup of ${momentText(restore.backup_at, nowMs)}`
    : 'Restored from a backup';
}

/** The amber note of a restore that stopped, until the next backup or restore. */
export function stoppedRestoreNote(
  backups: Backups,
  nowMs: number,
): { heading: string; body: string } | null {
  const restore = backups.last_restore;

  if (!backups.shows_stopped_restore || !restore) {
    return null;
  }

  const reason = restore.problem ? `${RESTORE_PROBLEMS[restore.problem]} ` : '';

  return {
    heading: `The restore of ${timeOrMoment(restore.ended_at, nowMs)} didn’t finish`,
    body: `${reason}Nothing was replaced, and Filamentry runs with the data it had.`,
  };
}

/** Only the time on the same day. */
function timeOrMoment(value: string, nowMs: number): string {
  return isToday(value, nowMs) ? (formatTime(value) ?? '') : momentText(value, nowMs);
}

/** "18:05" today, else "Thu 15 Jan, 18:05", also for yesterday. */
function timeOrDate(value: string, nowMs: number): string {
  const time = formatTime(value);

  return (
    (isToday(value, nowMs) ? time : joinDayAndTime(dateWords(value, nowMs), time)) ?? 'Unknown'
  );
}

function isToday(value: string, nowMs: number): boolean {
  return localDay(value) === localDay(new Date(nowMs).toISOString());
}

/** "Today, 03:00" */
export function choiceTitle(choice: BackupChoice, nowMs: number): string {
  const moment = momentText(choice.at, nowMs);

  return moment.charAt(0).toUpperCase() + moment.slice(1);
}

export function choiceDetail(choice: BackupChoice, nowMs: number): string {
  if (choice.whose === 'other_data') {
    return 'Holds other data';
  }

  if (choice.made_before_restore_at) {
    return `Made before the restore of ${timeOrMoment(choice.made_before_restore_at, nowMs)}`;
  }

  if (choice.changes_since === null) {
    return 'Changes since then unknown';
  }

  if (choice.changes_since === 0) {
    return 'Nothing changed since then.';
  }

  return `${changes(choice.changes_since)} since then`;
}

/** What is lost by going back to this backup. */
export function restoreWarning(choice: BackupChoice): { heading: string; body: string } {
  if (choice.whose === 'other_data') {
    return {
      heading: 'Everything in Filamentry now is lost',
      body:
        'This backup holds other data. You then sign in with the password of that data, and ' +
        'every device is signed out.',
    };
  }

  const body = 'The password from then comes back, and every device is signed out.';

  if (choice.made_before_restore_at) {
    return { heading: 'Everything since that restore is lost', body };
  }

  if (choice.changes_since === null) {
    return { heading: 'How many changes are lost isn’t known', body };
  }

  if (choice.changes_since === 0) {
    return { heading: 'Nothing changed since then.', body };
  }

  const verb = choice.changes_since === 1 ? 'is' : 'are';

  return { heading: `${changes(choice.changes_since)} since then ${verb} lost`, body };
}

function changes(count: number): string {
  return `${count} ${count === 1 ? 'change' : 'changes'}`;
}
