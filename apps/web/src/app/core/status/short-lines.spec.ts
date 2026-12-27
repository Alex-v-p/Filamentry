import type { components } from '../api/generated/api';
import {
  StorageFacts,
  aiStatusLine,
  lastBackupLine,
  offlineFoldersLine,
  storageProblemLine,
} from './short-lines';
import type { DiskState } from './storage-status';

type Backups = components['schemas']['BackupsOut'];

type Health = components['schemas']['HealthOut'];

const NOW = Date.parse('2026-01-15T18:00:00+01:00');

const DISK: DiskState = {
  free_bytes: 182_000_000_000,
  is_low: false,
  has_room_for_previews: true,
  has_room_for_files: true,
  can_save: true,
  can_reach_files: true,
  files_lost_at: null,
};

const BACKUPS: Backups = {
  good_count: 1,
  good_size_bytes: 514_000_000,
  other_data_count: 0,
  is_running: false,
  can_read_folder: true,
  is_restore_halfway: false,
  last_try: null,
  last_good: {
    name: '2026-01-15-0300',
    state: 'good',
    at: '2026-01-15T03:00:00+01:00',
    size_bytes: 514_000_000,
    problem: null,
  },
  none_since_restore_at: null,
  choices: [],
  own_models_since: 0,
  last_restore: null,
  shows_stopped_restore: false,
};

const HEALTH: Health = {
  checked_at: '2026-01-15T18:00:00+01:00',
  version: '0.1.0',
  worker: { state: 'working', stopped_at: null, not_done: [], waiting_jobs: 0 },
  offline_folders: [],
  printer: { state: 'working', since: null, paused_until: null },
  ai: { state: 'working', since: null, paused_until: null },
  is_all_well: true,
};

const STOPPED: Health = {
  ...HEALTH,
  worker: { state: 'stopped', stopped_at: null, not_done: ['printer'], waiting_jobs: 0 },
};

describe('the short line of storage', () => {
  const full: DiskState = { ...DISK, can_save: false, can_reach_files: false, is_low: true };
  const failed: Backups = {
    ...BACKUPS,
    last_try: { ...BACKUPS.last_good!, state: 'failed', problem: 'no_room' },
  };
  const never: Backups = { ...BACKUPS, last_good: null, own_models_since: 2 };
  const low: DiskState = { ...DISK, is_low: true, free_bytes: 2_100_000_000 };

  const cases: [string, StorageFacts][] = [
    ['Nobody watches the printer', { health: STOPPED, disk: full, backups: failed }],
    ['Your files can’t be reached', { health: HEALTH, disk: full, backups: failed }],
    ['Nothing can be saved', { disk: { ...full, can_reach_files: true }, backups: failed }],
    [
      'A restore was stopped halfway',
      { disk: low, backups: { ...failed, is_restore_halfway: true } },
    ],
    ['Last backup failed', { disk: low, backups: failed }],
    ['Backups can’t be read', { disk: low, backups: { ...never, can_read_folder: false } }],
    ['No backup yet', { disk: low, backups: never }],
    ['2.1 GB left', { disk: low, backups: BACKUPS }],
  ];

  it.each(cases)('says “%s” first', (line, facts) => {
    expect(storageProblemLine(facts)).toBe(line);
  });

  it('names a stopped part that doesn’t watch the printer', () => {
    const health: Health = { ...STOPPED, worker: { ...STOPPED.worker, not_done: ['files'] } };

    expect(storageProblemLine({ health })).toBe('Background work stopped');
  });

  it('counts a backup of other data as none', () => {
    const backups = { ...never, other_data_count: 1 };

    expect(storageProblemLine({ backups })).toBe('No backup yet');
    expect(lastBackupLine(backups, NOW)).toBe('');
  });

  it('asks for no backup while only demo models are there', () => {
    expect(storageProblemLine({ backups: { ...never, own_models_since: 0 } })).toBeNull();
  });

  it('gives the last backup, and nothing when that isn’t known', () => {
    expect(lastBackupLine(BACKUPS, NOW)).toBe('Last backup today at 03:00');
    expect(lastBackupLine(never, NOW)).toBe('');
    expect(lastBackupLine(undefined, NOW)).toBe('');
  });
});

describe('the short lines of folders and AI', () => {
  it('counts the folders that are offline', () => {
    const offline_folders = [{ name: 'Workshop PC', since: null }];

    expect(offlineFoldersLine({ ...HEALTH, offline_folders })).toBe('1 folder offline');
    expect(offlineFoldersLine(HEALTH)).toBeNull();
  });

  it('says when AI doesn’t answer, and nothing while that isn’t known', () => {
    const status = { name: 'Homelab AI node' } as components['schemas']['StatusOut'];

    expect(aiStatusLine({ ...status, state: 'ready' })).toBe('Homelab AI node, answering');
    expect(aiStatusLine({ ...status, state: 'unreachable' })).toBe('AI doesn’t answer');
    expect(aiStatusLine({ ...status, state: 'switched_off' })).toBe('Off');
    expect(aiStatusLine({ ...status, state: 'unknown' })).toBe('');
  });
});
