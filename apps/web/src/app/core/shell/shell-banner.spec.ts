import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import type { DiskState } from '../status/storage-status';
import { ShellBanner, bannerFor } from './shell-banner';

const FINE: DiskState = {
  free_bytes: 182_000_000_000,
  is_low: false,
  has_room_for_previews: true,
  has_room_for_files: true,
  can_save: true,
  can_reach_files: true,
  files_lost_at: null,
};

const LOW: DiskState = { ...FINE, is_low: true, has_room_for_previews: false };

const FULL: DiskState = { ...LOW, has_room_for_files: false };

const UNSAVEABLE: DiskState = { ...FULL, can_save: false };

const LOST: DiskState = { ...UNSAVEABLE, can_reach_files: false };

describe('ShellBanner offline', () => {
  const LOADED_AT = Date.parse('2026-01-15T18:16:00+01:00');

  function render() {
    const fixture = TestBed.createComponent(ShellBanner);
    const element = fixture.nativeElement as HTMLElement;

    fixture.componentRef.setInput('connection', 'offline');
    fixture.componentRef.setInput('loadedAt', LOADED_AT);

    const at = async (seconds: number) => {
      fixture.componentRef.setInput('nowMs', LOADED_AT + seconds * 1000);
      await fixture.whenStable();

      return {
        all: element.textContent,
        announced: element.querySelector('[role="status"]')!.textContent,
      };
    };

    return at;
  }

  it('moves the age every 30 s and announces nothing that changes with it', async () => {
    const at = render();
    const first = await at(41);

    expect((await at(59)).all).toBe(first.all);

    const later = await at(60);

    expect(later.all).not.toBe(first.all);
    expect(later.announced).toBe(first.announced);
  });
});

describe('which bar shows', () => {
  it('follows the order of D9, one at a time', () => {
    expect(bannerFor('offline', true, LOST)).toBe('unreachable');
    expect(bannerFor('online', true, LOST)).toBe('files-lost');
    expect(bannerFor('online', true, FULL)).toBe('disk-full');
    expect(bannerFor('online', true, LOW)).toBe('not-private');
    expect(bannerFor('online', false, LOW)).toBe('disk-low');
  });

  it('puts “nothing can be saved” in place of “the disk is full”', () => {
    expect(bannerFor('online', false, UNSAVEABLE)).toBe('cannot-save');
  });

  it('shows none when all is well or nothing is known', () => {
    expect(bannerFor('online', false, FINE)).toBeNull();
    expect(bannerFor('online', false, null)).toBeNull();
  });
});

describe('ShellBanner disk', () => {
  async function render(disk: DiskState, pageTellsDisk = false) {
    TestBed.configureTestingModule({ providers: [provideRouter([])] });

    const fixture = TestBed.createComponent(ShellBanner);
    const element = fixture.nativeElement as HTMLElement;

    fixture.componentRef.setInput('connection', 'online');
    fixture.componentRef.setInput('nowMs', 0);
    fixture.componentRef.setInput('disk', disk);
    fixture.componentRef.setInput('pageTellsDisk', pageTellsDisk);
    await fixture.whenStable();

    return {
      text: element.textContent!.replace(/\s+/g, ' ').trim(),
      button: element.querySelector('a')?.textContent?.trim(),
      to: element.querySelector('a')?.getAttribute('href'),
    };
  }

  it('says that the disk is full, with a way to free space', async () => {
    const bar = await render(FULL);

    expect(bar.text).toContain(
      'The disk is full. New files can’t be added. Weighing, planning and signing in still work.',
    );
    expect(bar.button).toBe('Free up space');
    expect(bar.to).toBe('/storage');
  });

  it('says it without the button on Storage and backup itself', async () => {
    const bar = await render(FULL, true);

    expect(bar.text).toContain('The disk is full.');
    expect(bar.button).toBeUndefined();
  });

  it('says that nothing can be saved', async () => {
    const bar = await render(UNSAVEABLE);

    expect(bar.text).toContain(
      'The disk is completely full. Nothing can be saved, also no weights. ' +
        'Clear the cache, or free space on the server.',
    );
  });

  it('says that new models get no pictures on an almost full disk', async () => {
    const bar = await render(LOW);

    expect(bar.text).toContain('The disk is almost full. New models get no pictures.');
    expect(bar.button).toBe('Free up space');
  });

  it('says that the files can’t be reached, except on the page that has a note', async () => {
    const bar = await render(LOST);

    expect(bar.text).toContain('Your files can’t be reached. Nothing was deleted.');
    expect(bar.button).toBe('See what works');
  });

  it('leaves the bar out on the page that has the note', async () => {
    expect((await render(LOST, true)).text).toBe('');
  });
});
