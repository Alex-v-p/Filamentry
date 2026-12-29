import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import type { components } from '../../core/api/generated/api';
import { forgetKeptSaves } from '../../core/saves/save-testing';
import { Connection } from '../../core/shell/connection';
import { button, loseConnection, press } from '../settings/testing';
import { StoragePage } from './storage-page';

type Storage = components['schemas']['StorageOut'];

type Choice = components['schemas']['BackupChoiceOut'];

const STORAGE: Storage = {
  rows: [
    { kind: 'originals', size_bytes: 412_000_000, has_newer_changes: null },
    { kind: 'database', size_bytes: 64_000_000, has_newer_changes: null },
    { kind: 'previews', size_bytes: 96_000_000, has_newer_changes: null },
    { kind: 'pictures', size_bytes: null, has_newer_changes: null },
    { kind: 'cache', size_bytes: 210_000_000, has_newer_changes: null },
  ],
  counted_at: null,
  disk: {
    free_bytes: null,
    is_low: false,
    has_room_for_previews: true,
    has_room_for_files: true,
    can_save: true,
    can_reach_files: true,
    files_lost_at: null,
  },
  backups: {
    good_count: 0,
    good_size_bytes: 0,
    other_data_count: 0,
    is_running: false,
    can_read_folder: true,
    is_restore_halfway: false,
    last_try: null,
    last_good: null,
    none_since_restore_at: null,
    choices: [],
    own_models_since: 1,
    last_restore: null,
    shows_stopped_restore: false,
  },
};

async function openPage(storage = STORAGE) {
  TestBed.configureTestingModule({
    providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
  });

  const http = TestBed.inject(HttpTestingController);
  const fixture = TestBed.createComponent(StoragePage);
  const element = fixture.nativeElement as HTMLElement;

  await fixture.whenStable();
  http.expectOne('/api/v1/storage').flush(storage);
  await vi.waitFor(() => expect(element.textContent).toContain('Original files'));

  const text = () => element.textContent!.replace(/\s+/g, ' ');

  return { http, text, element };
}

afterEach(() => {
  forgetKeptSaves();
  document.querySelectorAll('.cdk-overlay-container').forEach((found) => found.remove());
});

describe('storage and backup', () => {
  it('shows what isn’t known as unknown', async () => {
    const { text } = await openPage();

    expect(text()).toContain('Unknown');
    expect(text()).toContain('Space used by Filamentry unknown');
    // One row that can't be read isn't still being added up.
    expect(text()).not.toContain('Adding up the space used.');
    expect(text()).toContain('free space on the disk unknown');
    expect(text().match(/Not in any backup yet/g)).toEqual(['Not in any backup yet']);
    expect(text()).not.toContain('Backed up');
  });

  it('uses the watched-folder list to distinguish an empty list from an unknown one', async () => {
    const { http, element } = await openPage();
    const health: components['schemas']['HealthOut'] = {
      checked_at: '2026-01-15T17:00:00Z',
      version: '0.1.0',
      worker: { state: 'working', stopped_at: null, not_done: [], waiting_jobs: 0 },
      offline_folders: [],
      printer: { state: 'off', since: null, paused_until: null },
      ai: { state: 'off', since: null, paused_until: null },
      is_all_well: true,
    };
    const folderRow = () =>
      [...element.querySelectorAll('app-health-section li')].find((item) =>
        item.textContent?.includes('Watched folders'),
      );

    http.expectOne('/api/v1/storage/health').flush(health);
    await vi.waitFor(() => expect(folderRow()?.textContent).toContain('Unknown'));

    http.expectOne('/api/v1/imports/folders').flush([]);
    await vi.waitFor(() => expect(folderRow()?.textContent).toContain('No watched folder'));
  });

  it('keeps the small size together in the size column', async () => {
    const rows = STORAGE.rows.map((row) =>
      row.kind === 'originals' ? { ...row, size_bytes: 500 } : row,
    );
    const { element } = await openPage({ ...STORAGE, rows });
    const size = [...element.querySelectorAll('app-space-section li p')].find(
      (part) => part.textContent?.trim() === 'Less than 1 MB',
    );

    expect(size?.classList.contains('whitespace-nowrap')).toBe(true);
    expect(size?.classList.contains('min-[900px]:col-start-3')).toBe(true);
  });

  it('says that it is adding up until the first count is done', async () => {
    const rows = STORAGE.rows.map((row) => ({ ...row, size_bytes: null }));
    const { text } = await openPage({ ...STORAGE, rows });

    expect(text()).toContain('Adding up the space used.');
  });

  it('has no button that makes, restores or removes a backup', async () => {
    await openPage();

    const names = [...document.querySelectorAll('button')].map((found) =>
      found.textContent!.trim(),
    );

    expect(names.filter((name) => /back ?up|restore|remove|delete/i.test(name))).toEqual([
      'How to make a backup',
      'How to restore',
    ]);
  });

  it('opens the steps for a new server without a backup on this one', async () => {
    await openPage();

    await press(button('How to restore'));

    await vi.waitFor(() => expect(document.body.textContent).toContain('Restore on a new server'));
    expect(button('Copy the steps')).toBeTruthy();
  });

  it('keeps the chosen backup when a new one is made meanwhile', async () => {
    const other: Choice = {
      name: '2026-01-15-0300',
      at: '2026-01-15T03:00:00+01:00',
      size_bytes: 514_000_000,
      whose: 'other_data',
      changes_since: null,
      made_before_restore_at: null,
      is_suggested: true,
    };
    const own: Choice = { ...other, name: '2026-01-15-1800', whose: 'yours', changes_since: 0 };
    const withChoices = (...choices: Choice[]): Storage => ({
      ...STORAGE,
      backups: { ...STORAGE.backups, good_count: choices.length, other_data_count: 1, choices },
    });
    const { http, text } = await openPage(withChoices(other));

    await press(button('How to restore'));
    await vi.waitFor(() => expect(document.body.textContent).toContain('Holds other data'));
    expect(document.body.textContent).toContain('Everything in Filamentry now is lost');
    expect(document.body.textContent).toContain('./scripts/restore 2026-01-15-0300');

    // The page asks again while the window is open: every 30 seconds, or when the server is back.
    await loseConnection();
    TestBed.inject(Connection).answered(false);

    const after = withChoices(own, { ...other, is_suggested: false });

    await vi.waitFor(() => http.expectOne('/api/v1/storage').flush(after));
    await vi.waitFor(() => expect(text()).toContain('2 backups on this server'));

    expect(document.body.textContent).toContain('./scripts/restore 2026-01-15-0300');
    expect(document.querySelector<HTMLInputElement>('input[type=radio]:checked')).toBeTruthy();
  });

  it('chooses nothing and warns of nothing when all are from before a restore', async () => {
    const restoredAt = '2026-01-15T18:05:00+01:00';
    const left: Choice = {
      name: '2026-01-15-1800',
      at: '2026-01-15T18:00:00+01:00',
      size_bytes: 514_000_000,
      whose: 'before_restore',
      changes_since: null,
      made_before_restore_at: restoredAt,
      is_suggested: false,
    };
    const backups: Storage['backups'] = {
      ...STORAGE.backups,
      good_count: 1,
      good_size_bytes: 514_000_000,
      none_since_restore_at: restoredAt,
      choices: [left],
    };
    const { text } = await openPage({ ...STORAGE, backups });

    expect(text()).toContain('There is no backup since the restore of');
    expect(text()).toContain('1 backup on this server takes 514 MB, not counted above.');

    await press(button('How to restore'));
    await vi.waitFor(() =>
      expect(document.body.textContent).toContain('Choose a backup above to see the command.'),
    );

    expect(document.querySelector('input[type=radio]:checked')).toBeNull();
    expect(document.body.textContent).not.toContain('Everything since that restore is lost');
    expect(document.body.textContent).not.toContain('./scripts/restore');
  });

  it('clears the previews only after the question', async () => {
    const { http } = await openPage();

    await press(button('Clear previews'));
    await vi.waitFor(() => expect(button('Keep them')).toBeTruthy());
    expect(document.body.textContent).toContain(
      'This frees 96 MB. Your files, notes and history stay.',
    );
    await press(button('Keep them'));

    http.expectNone('/api/v1/storage/previews/clear');
  });

  it('clears the cache at once, with a key', async () => {
    const { http } = await openPage();

    await press(button('Clear cache'));

    const sent = http.expectOne('/api/v1/storage/cache/clear');

    expect(sent.request.headers.get('Idempotency-Key')).toBeTruthy();
    sent.flush({ freed_bytes: 210_000_000, has_room_for_previews: true });
    await vi.waitFor(() => expect(document.body.textContent).toContain('210 MB freed'));
  });

  it('explains a refused clear by the cache button and can retry from there', async () => {
    const { http } = await openPage();
    const url = '/api/v1/storage/cache/clear';

    await press(button('Clear cache'));
    http
      .expectOne(url)
      .flush(
        { code: 'unavailable', detail: 'The cache can’t be reached.' },
        { status: 422, statusText: 'Unprocessable Entity' },
      );
    await vi.waitFor(() =>
      expect(document.querySelector('app-space-section')?.textContent).toContain(
        'The cache can’t be reached.',
      ),
    );

    const retry = [
      ...document.querySelectorAll<HTMLButtonElement>('app-space-section button'),
    ].find((item) => item.textContent?.trim() === 'Try again')!;
    await press(retry);
    http.expectOne(url);
  });
});
