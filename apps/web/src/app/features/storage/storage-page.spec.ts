import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import type { components } from '../../core/api/generated/api';
import { forgetKeptSaves } from '../../core/saves/save-testing';
import { button, press } from '../settings/testing';
import { StoragePage } from './storage-page';

type Storage = components['schemas']['StorageOut'];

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
    is_running: false,
    last_try: null,
    last_good: null,
    choices: [],
    own_models_since: 1,
    last_restore: null,
    shows_stopped_restore: false,
  },
};

async function openPage() {
  TestBed.configureTestingModule({
    providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
  });

  const http = TestBed.inject(HttpTestingController);
  const fixture = TestBed.createComponent(StoragePage);
  const element = fixture.nativeElement as HTMLElement;

  await fixture.whenStable();
  http.expectOne('/api/v1/storage').flush(STORAGE);
  await vi.waitFor(() => expect(element.textContent).toContain('Original files'));

  const text = () => element.textContent!.replace(/\s+/g, ' ');

  return { http, text };
}

afterEach(() => {
  forgetKeptSaves();
  document.querySelectorAll('.cdk-overlay-container').forEach((found) => found.remove());
});

describe('storage and backup', () => {
  it('shows what isn’t known as unknown', async () => {
    const { text } = await openPage();

    expect(text()).toContain('Adding up the space used.');
    expect(text()).toContain('Unknown');
    expect(text()).toContain('free space on the disk unknown');
    expect(text()).toContain('Not in any backup yet');
    expect(text()).not.toContain('Backed up');
  });

  it('has no button that makes, restores or removes a backup', async () => {
    await openPage();

    const names = [...document.querySelectorAll('button')].map((found) =>
      found.textContent!.trim(),
    );

    expect(names.filter((name) => /back ?up|restore|remove|delete/i.test(name))).toEqual([
      'How to back up',
      'How to restore',
    ]);
  });

  it('opens the steps for a new server without a backup on this one', async () => {
    await openPage();

    await press(button('How to restore'));

    await vi.waitFor(() =>
      expect(document.body.textContent).toContain('Restore on a new server'),
    );
    expect(button('Copy the steps')).toBeTruthy();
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
});
