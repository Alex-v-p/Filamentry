/* The texts are those of docs/design/D9.md, "Backup", and boards F24 and F26. */
import {
  BackupChoice,
  Backups,
  backupNote,
  choiceDetail,
  choiceTitle,
  countLine,
  restoreWarning,
  restoredHeading,
  rowBackupText,
  stoppedRestoreNote,
} from './backup-words';

const NOW = Date.parse('2026-01-15T18:00:00+01:00');

const GOOD: NonNullable<Backups['last_good']> = {
  name: '2026-01-15-0300',
  state: 'good',
  at: '2026-01-15T03:00:00+01:00',
  size_bytes: 514_000_000,
  problem: null,
};

function facts(changes: Partial<Backups> = {}): Backups {
  return {
    good_count: 1,
    good_size_bytes: 514_000_000,
    other_data_count: 0,
    is_running: false,
    can_read_folder: true,
    is_restore_halfway: false,
    last_try: GOOD,
    last_good: GOOD,
    none_since_restore_at: null,
    choices: [],
    own_models_since: 0,
    last_restore: null,
    shows_stopped_restore: false,
    ...changes,
  };
}

const NONE = facts({ good_count: 0, good_size_bytes: 0, last_try: null, last_good: null });

/** One good backup on the server, of another Filamentry. */
const OTHER = facts({ other_data_count: 1, last_try: null, last_good: null });

describe('the note about backups', () => {
  it('names a fine one, what is in it and what is left out', () => {
    const note = backupNote(facts(), NOW)!;

    expect(note.kind).toBe('ok');
    expect(note.heading).toBe('Last backup today at 03:00');
    expect(note.body).toBe(
      '514 MB: your files, photos, pictures with alerts, and the database with your settings. ' +
        'What changed since then isn’t in it yet. Left out: previews and cache, which can be ' +
        'made again, and the installation settings.',
    );
  });

  it('says before anything else that a restore was stopped halfway', () => {
    const last_restore = {
      backup_name: GOOD.name,
      backup_at: GOOD.at,
      ended_at: '2026-01-15T17:05:00+01:00',
      outcome: 'restored' as const,
      problem: null,
    };
    const halfway = facts({ is_restore_halfway: true, last_restore });

    expect(backupNote(halfway, NOW)).toEqual({
      kind: 'bad',
      icon: 'x',
      heading: 'A restore was stopped halfway',
      body:
        'The data you had is still there. Run ./scripts/restore on the server: it asks whether ' +
        'to finish or to go back. Until then no backup can be made.',
      offersHowTo: false,
    });
    expect(restoredHeading(halfway, NOW)).toBeNull();
    expect(restoredHeading({ ...halfway, is_restore_halfway: false }, NOW)).not.toBeNull();
  });

  it.each([
    ['no_folder', 'The folder for it couldn’t be made.'],
    ['restore_halfway', 'A restore was stopped halfway.'],
  ] as const)('tells why there is no folder of the last try: %s', (problem, reason) => {
    const failed = { ...GOOD, at: '2026-01-15T17:00:00+01:00', state: 'failed' as const, problem };
    const note = backupNote(facts({ last_try: failed }), NOW)!;

    expect(note.kind).toBe('bad');
    expect(note.heading).toBe('The backup of today, 17:00 failed');
    expect(note.body).toBe(`${reason} The last good one is from today, 03:00.`);
  });

  it('claims nothing about backups that can’t be read', () => {
    const closed = { ...NONE, can_read_folder: false, own_models_since: 1 };
    const row = { kind: 'database' as const, size_bytes: 1, has_newer_changes: null };

    expect(backupNote(closed, NOW)!.heading).toBe('Whether there is a backup is unknown');
    expect(rowBackupText(row, closed, NOW)).toBe('Unknown');
  });

  it('says that there is none, from the first model of your own', () => {
    const note = backupNote({ ...NONE, own_models_since: 1 }, NOW)!;

    expect(note.kind).toBe('warn');
    expect(note.heading).toBe('There is no backup yet');
    expect(note.body).toBe(
      'If this disk breaks, your models and history are gone. It takes about 10 minutes to set up.',
    );
  });

  it('says nothing about a missing one while there are only demo models', () => {
    expect(backupNote(NONE, NOW)).toBeNull();
  });

  it('says that a backup of other data is none of this data', () => {
    const one = backupNote({ ...OTHER, own_models_since: 1 }, NOW)!;
    const three = { ...OTHER, good_count: 3, other_data_count: 3, own_models_since: 1 };

    expect(one.kind).toBe('warn');
    expect(one.offersHowTo).toBe(true);
    expect(one.heading).toBe('There is no backup of this data yet');
    expect(one.body).toBe(
      'If this disk breaks, your models and history are gone. The backup on this server holds ' +
        'other data. It takes about 10 minutes to set up.',
    );
    expect(backupNote(three, NOW)!.body).toContain('The 3 backups on this server hold other data.');
  });

  it('says that there is none since a restore, and nothing about other data', () => {
    const none_since_restore_at = '2026-01-15T17:05:00+01:00';
    const left = { ...OTHER, good_count: 2, own_models_since: 1, none_since_restore_at };
    const nextDay = NOW + 86_400_000;

    expect(backupNote(left, NOW)).toEqual({
      kind: 'warn',
      icon: 'warn',
      heading: 'There is no backup since the restore of 17:05',
      body: 'If this disk breaks, everything since that restore is gone.',
      offersHowTo: true,
    });
    expect(backupNote(left, nextDay)!.heading).toBe(
      'There is no backup since the restore of Thu 15 Jan, 17:05',
    );
    expect(backupNote({ ...left, own_models_since: 0 }, NOW)).toBeNull();
  });

  it('tells a failed try after a restore without a backup since', () => {
    const failed = { ...GOOD, state: 'failed' as const, problem: 'no_room' as const };
    const none_since_restore_at = '2026-01-15T17:05:00+01:00';
    const left = { ...OTHER, last_try: failed, none_since_restore_at };

    expect(backupNote(left, NOW)!.body).toBe(
      'The backup disk was full. There is no good backup since the restore of 17:05.',
    );
    expect(backupNote(left, NOW + 86_400_000)!.body).toBe(
      'The backup disk was full. There is no good backup since the restore of Thu 15 Jan, 17:05.',
    );
  });

  it('says nothing about other data while there are only demo models', () => {
    expect(backupNote(OTHER, NOW)).toBeNull();
  });

  it('tells a failed first try beside other data', () => {
    const failed = { ...GOOD, state: 'failed' as const, problem: 'no_room' as const };

    expect(backupNote({ ...OTHER, last_try: failed }, NOW)!.body).toBe(
      'The backup disk was full. There is no good backup of this data yet.',
    );
  });

  it('is fine with one of your own beside other data', () => {
    expect(backupNote(facts({ good_count: 2, other_data_count: 1 }), NOW)!.kind).toBe('ok');
  });

  it('turns amber after 7 times 24 hours and counts calendar days', () => {
    const old = { ...GOOD, at: '2026-01-06T23:00:00+01:00' };
    const note = backupNote(facts({ last_good: old, own_models_since: 2 }), NOW)!;

    expect(note.kind).toBe('warn');
    expect(note.heading).toBe('Last backup 9 days ago');
    expect(note.body).toBe('You added 2 models since then.');
  });

  it('is still fine after exactly 7 days', () => {
    const week = { ...GOOD, at: '2026-01-08T18:00:00+01:00' };

    expect(backupNote(facts({ last_good: week }), NOW)!.kind).toBe('ok');
  });

  it('puts a failed try first and names the good one before it', () => {
    const failed = { ...GOOD, state: 'failed' as const, problem: 'no_room' as const };
    const before = { ...GOOD, at: '2026-01-14T03:00:00+01:00' };
    const note = backupNote(facts({ last_try: failed, last_good: before }), NOW)!;

    expect(note.kind).toBe('bad');
    expect(note.heading).toBe('The backup of today, 03:00 failed');
    expect(note.body).toBe('The backup disk was full. The last good one is from yesterday, 03:00.');
  });

  it('says that there is no good one after a failed first try', () => {
    const cutOff = { ...GOOD, state: 'failed' as const, at: null, problem: 'cut_off' as const };
    const note = backupNote({ ...NONE, last_try: cutOff }, NOW)!;

    expect(note.heading).toBe('The last backup failed');
    expect(note.body).toBe('It didn’t finish. There is no good backup yet.');
  });

  it('never passes off an unknown time or size as fine or as nothing', () => {
    const noTime = backupNote(facts({ last_good: { ...GOOD, at: null } }), NOW)!;
    const noSize = backupNote(facts({ last_good: { ...GOOD, size_bytes: null } }), NOW)!;

    expect(noTime.kind).toBe('warn');
    expect(noTime.heading).toBe('When the last backup was made is unknown');
    expect(noSize.body).toContain('Its size is unknown.');
    expect(noSize.body).not.toContain('0 MB');
  });
});

describe('the backup column of the table', () => {
  const row = { kind: 'database' as const, size_bytes: 1, has_newer_changes: false };

  it('follows the last good backup', () => {
    expect(rowBackupText(row, facts(), NOW)).toBe('In the backup of today, 03:00');
    expect(rowBackupText({ ...row, has_newer_changes: true }, facts(), NOW)).toBe(
      'In the backup of today, 03:00, newer changes not yet',
    );
  });

  it('says so without a good one', () => {
    expect(rowBackupText(row, NONE, NOW)).toBe('Not in any backup yet');
    expect(rowBackupText(row, OTHER, NOW)).toBe('Not in any backup yet');
  });
});

describe('the line about the room the backups take', () => {
  it('has a singular', () => {
    expect(countLine(facts())).toBe('1 backup on this server takes 514 MB, not counted above.');
  });

  it('counts several', () => {
    expect(countLine(facts({ good_count: 3, good_size_bytes: 1_500_000_000 }))).toBe(
      '3 backups on this server take 1.5 GB, not counted above. Filamentry never removes one.',
    );
  });

  it('says that one holds other data', () => {
    expect(countLine(OTHER)).toBe(
      '1 backup on this server takes 514 MB, not counted above. It holds other data.',
    );
  });

  it.each([
    [1, '1 of them holds other data.'],
    [2, '2 of them hold other data.'],
    [3, 'They hold other data.'],
  ])('says that %d of 3 hold other data', (other_data_count, end) => {
    expect(countLine(facts({ good_count: 3, other_data_count }))).toBe(
      '3 backups on this server take 514 MB, not counted above. ' +
        `Filamentry never removes one. ${end}`,
    );
  });

  it('calls an unknown size unknown', () => {
    expect(countLine(facts({ good_size_bytes: null }))).toBe(
      '1 backup on this server takes an unknown amount of room, not counted above.',
    );
  });

  it('is left out without one', () => {
    expect(countLine(NONE)).toBe('');
  });
});

describe('after a restore', () => {
  const restore = {
    backup_name: GOOD.name,
    backup_at: GOOD.at,
    ended_at: '2026-01-15T18:00:00+01:00',
    outcome: 'restored' as const,
    problem: null,
  };

  it('says which backup was put back, for 7 days', () => {
    const backups = facts({ last_restore: restore });

    expect(restoredHeading(backups, NOW)).toBe('Restored from the backup of today, 03:00');
    expect(restoredHeading(backups, NOW + 8 * 86_400_000)).toBeNull();
  });

  it('says why one stopped and that nothing was replaced', () => {
    const stopped = {
      ...restore,
      ended_at: '2026-01-15T18:05:00+01:00',
      outcome: 'stopped' as const,
      problem: 'file_damaged' as const,
    };
    const note = stoppedRestoreNote(
      facts({ last_restore: stopped, shows_stopped_restore: true }),
      NOW,
    )!;

    expect(note.heading).toBe('The restore of 18:05 didn’t finish');
    expect(note.body).toBe(
      'One file in that backup is damaged. Nothing was replaced, and Filamentry runs with the ' +
        'data it had.',
    );
  });
});

describe('a backup to go back to', () => {
  const choice: BackupChoice = {
    name: GOOD.name,
    at: GOOD.at!,
    size_bytes: 514_000_000,
    whose: 'yours',
    changes_since: 14,
    made_before_restore_at: null,
    is_suggested: true,
  };

  it('is named by its day and what came since', () => {
    expect(choiceTitle(choice, NOW)).toBe('Today, 03:00');
    expect(choiceDetail(choice, NOW)).toBe('14 changes since then');
    expect(restoreWarning(choice)).toEqual({
      heading: '14 changes since then are lost',
      body: 'The password from then comes back, and every device is signed out.',
    });
  });

  it('warns of no loss when nothing changed', () => {
    const same = { ...choice, changes_since: 0 };

    expect(restoreWarning(same).heading).toBe('Nothing changed since then.');
  });

  it('says that everything since a restore is lost', () => {
    const older = {
      ...choice,
      whose: 'before_restore' as const,
      changes_since: null,
      made_before_restore_at: '2026-01-15T18:05:00+01:00',
    };

    expect(choiceDetail(older, NOW)).toBe('Made before the restore of 18:05');
    expect(restoreWarning(older).heading).toBe('Everything since that restore is lost');
  });

  it('says that one holds other data, and what restoring it means', () => {
    const other = { ...choice, whose: 'other_data' as const, changes_since: null };

    expect(choiceTitle(other, NOW)).toBe('Today, 03:00');
    expect(choiceDetail(other, NOW)).toBe('Holds other data');
    expect(restoreWarning(other)).toEqual({
      heading: 'Everything in Filamentry now is lost',
      body:
        'This backup holds other data. You then sign in with the password of that data, and ' +
        'every device is signed out.',
    });
  });

  it('calls an unknown number of changes unknown', () => {
    const unknown = { ...choice, changes_since: null };

    expect(choiceDetail(unknown, NOW)).toBe('Changes since then unknown');
    expect(restoreWarning(unknown).heading).toBe('How many changes are lost isn’t known');
  });
});
