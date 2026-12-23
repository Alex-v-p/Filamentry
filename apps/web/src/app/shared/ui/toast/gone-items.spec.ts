import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import type { SessionState } from '../../../core/auth/session-store';
import { PendingSaves } from '../../../core/saves/pending-saves';
import { apiProblem, NO_CONNECTION } from '../../../core/saves/save-testing';
import { ItemRef } from '../../../core/saves/typed-text';
import { Clipboard } from '../feedback/clipboard';
import { cleanUpPage, openPanes, setUpSurfaces, settle } from '../surface/surface-testing';
import { GoneItems } from './gone-items';
import { UnsavedToast } from './unsaved-toast';

const MODEL: ItemRef = { noun: 'model', id: 12 };

const DELETED = apiProblem('not_found', 404);

async function setUp() {
  const session = signal<SessionState>('signed_in');

  await setUpSurfaces({ session });
  TestBed.inject(UnsavedToast);

  const pending = TestBed.inject(PendingSaves);
  const goneItems = TestBed.inject(GoneItems);
  const write = vi.spyOn(TestBed.inject(Clipboard), 'write').mockResolvedValue(true);
  const reopen = vi.fn();
  const add = async (id: string, label: string, text: string) => {
    pending.keep({
      id,
      name: 'Cable comb',
      title: 'Cable comb',
      about: 'Model',
      item: MODEL,
      changes: [{ label, text }],
      reopen,
      contents: null,
      save: null,
      problem: null,
      saved: () => undefined,
      released: () => undefined,
    });
    await settle();
  };

  await add('edit-model-12', 'Description', 'Holds five cables.');

  return { session, pending, goneItems, write, reopen, add };
}

const toast = () => document.querySelector('app-toast span')?.textContent ?? '';

const dialog = () => openPanes()[0]?.textContent ?? '';

async function click(label: string, within = '.cdk-overlay-pane'): Promise<void> {
  const buttons = [...document.querySelectorAll<HTMLElement>(`${within} button`)];

  buttons
    .find(
      (button) =>
        button.textContent?.trim() === label || button.getAttribute('aria-label') === label,
    )!
    .click();
  await settle();
}

afterEach(cleanUpPage);

describe('a record that was deleted elsewhere', () => {
  it('is only believed when the server says so', async () => {
    const { goneItems } = await setUp();
    const otherFailures = [
      NO_CONNECTION,
      apiProblem('internal_error', 500),
      apiProblem('not_signed_in', 401),
      apiProblem('preview_not_ready', 404),
    ];

    for (const failure of otherFailures) {
      expect(goneItems.report(MODEL, failure)).toBe(false);
    }

    expect(goneItems.report({ noun: 'model', id: 13 }, DELETED)).toBe(false);
    await settle();
    expect(openPanes()).toHaveLength(0);
  });

  it('shows the typed text of all its forms, and keeps it when closed', async () => {
    const { goneItems, pending, add } = await setUp();

    await add('rename-model-12', 'Name', 'Cable guide');
    expect(goneItems.report(MODEL, DELETED)).toBe(true);
    await settle();
    expect(dialog()).toContain('Holds five cables.');
    expect(dialog()).toContain('Cable guide');
    expect(toast()).toBe('');

    await click('Close');
    expect(openPanes()).toHaveLength(0);
    expect(toast()).not.toBe('');
    expect(pending.unsaved()).toHaveLength(2);
  });

  it('comes back from the toast, although the page reads nothing again', async () => {
    const { goneItems, reopen } = await setUp();

    await click('Open again', 'app-toast');
    expect(reopen).toHaveBeenCalledOnce();

    goneItems.report(MODEL, DELETED);
    await settle();
    await click('Close');
    await click('Open again', 'app-toast');
    expect(dialog()).toContain('Holds five cables.');
    expect(reopen).toHaveBeenCalledOnce();
  });

  it('stays open while copying, and says when that fails', async () => {
    const { goneItems, write } = await setUp();

    goneItems.report(MODEL, DELETED);
    await settle();
    await click('Copy my text');
    expect(write).toHaveBeenCalledWith('Description: Holds five cables.');
    expect(dialog()).toContain('Copied');

    write.mockResolvedValue(false);
    await click('Copy my text');
    expect(dialog()).toContain('Couldn’t copy. Select the text and copy it yourself.');
    expect(openPanes()).toHaveLength(1);
  });

  it('forgets the text after Discard', async () => {
    const { goneItems, pending } = await setUp();

    goneItems.report(MODEL, DELETED);
    await settle();
    await click('Discard');
    expect(openPanes()).toHaveLength(0);
    expect(toast()).toBe('');
    expect(pending.hasAny()).toBe(false);
  });

  it('takes the text off the screen when the session ends', async () => {
    const { goneItems, session } = await setUp();

    goneItems.report(MODEL, DELETED);
    await settle();
    session.set('signed_out');
    await settle();
    expect(openPanes()).toHaveLength(0);
  });
});
