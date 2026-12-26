import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import type { SessionState } from '../../../core/auth/session-store';
import { KeptSave } from '../../../core/saves/kept-save';
import { PendingSaves } from '../../../core/saves/pending-saves';
import { apiProblem, NO_CONNECTION } from '../../../core/saves/save-testing';
import { ItemRef } from '../../../core/saves/typed-text';
import { Clipboard } from '../feedback/clipboard';
import { cleanUpPage, openPanes, press, setUpSurfaces, settle } from '../surface/surface-testing';
import { GoneItems } from './gone-items';
import { UnsavedToast } from './unsaved-toast';

const MODEL: ItemRef = { noun: 'model', id: 12 };

const DELETED = apiProblem('not_found', 404);

async function setUp({ hasUnsaved = true } = {}) {
  const session = signal<SessionState>('signed_in');

  await setUpSurfaces({ session });
  TestBed.inject(UnsavedToast);

  const pending = TestBed.inject(PendingSaves);
  const goneItems = TestBed.inject(GoneItems);
  const write = vi.spyOn(TestBed.inject(Clipboard), 'write').mockResolvedValue(true);
  const reopen = vi.fn();
  const add = async (id: string, label: string, text: string, item = MODEL) => {
    pending.keep({
      id,
      name: 'Cable comb',
      title: 'Cable comb',
      about: 'Model',
      item,
      changes: text ? [{ label, text }] : [],
      reopen,
      contents: null,
      save: null,
      problem: null,
      saved: () => undefined,
      released: () => undefined,
    });
    await settle();
  };

  if (hasUnsaved) {
    await add('edit-model-12', 'Description', 'Holds five cables.');
  }

  return { session, pending, goneItems, write, reopen, add };
}

const toast = () => document.querySelector('app-toast span')?.textContent ?? '';

const dialog = () => openPanes()[0]?.textContent ?? '';

const labels = () =>
  [...document.querySelectorAll<HTMLElement>('[data-surface-buttons] button')].map((button) =>
    button.textContent?.trim(),
  );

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

  it('is only remembered after a refresh, and then shown by "Open again"', async () => {
    const { goneItems, reopen } = await setUp();

    expect(goneItems.noteDeleted(MODEL, DELETED)).toBe(true);
    await settle();
    expect(openPanes()).toHaveLength(0);

    await click('Open again', 'app-toast');
    expect(dialog()).toContain('Holds five cables.');
    expect(reopen).not.toHaveBeenCalled();
  });

  it('is shown from the list of several things that are not saved', async () => {
    const { goneItems, reopen, add } = await setUp();

    await add('edit-model-13', 'Name', 'Cable guide', { noun: 'model', id: 13 });
    goneItems.noteDeleted(MODEL, DELETED);
    await click('Show', 'app-toast');
    // The oldest comes first.
    await click('Open again');
    expect(dialog()).toContain('Holds five cables.');
    expect(dialog()).not.toContain('Cable guide');
    expect(reopen).not.toHaveBeenCalled();
  });

  it('is closed by Escape, and the text stays', async () => {
    const { goneItems, pending } = await setUp();

    goneItems.report(MODEL, DELETED);
    await settle();
    press('Escape');
    await settle();
    expect(openPanes()).toHaveLength(0);
    expect(toast()).not.toBe('');
    expect(pending.unsaved()).toHaveLength(1);
  });

  it('still has the typed text after a reload', async () => {
    const before = await setUp({ hasUnsaved: false });
    const kept: KeptSave = {
      id: 'edit-model-12',
      name: 'Cable comb',
      title: 'Cable comb',
      about: 'Model',
      doing: 'saving Cable comb',
      savedText: 'Cable comb saved',
      address: '/models/12',
      key: 'key',
      problem: { ...DELETED },
      contents: {},
      item: MODEL,
      changes: [{ label: 'Description', text: 'Holds five cables.' }],
    };

    before.pending.keepOverReload(kept);
    TestBed.resetTestingModule();

    const { goneItems } = await setUp({ hasUnsaved: false });

    await settle();
    expect(goneItems.report(MODEL, DELETED)).toBe(true);
    await settle();
    expect(dialog()).toContain('Holds five cables.');
  });

  describe('without any typed text', () => {
    const waysOut: [string, () => Promise<void>][] = [
      ['the button', () => click('Close', '[data-surface-buttons]')],
      ['the cross', () => click('Close')],
      [
        'Escape',
        async () => {
          press('Escape');
          await settle();
        },
      ],
    ];

    it.each(waysOut)('has only a button to close, and %s ends it for good', async (_, leave) => {
      const { goneItems, pending, add } = await setUp({ hasUnsaved: false });

      await add('edit-model-12', 'Picture', '');
      goneItems.report(MODEL, DELETED);
      await settle();
      expect(labels()).toEqual(['Close']);
      expect(dialog()).not.toContain('What you typed is still here.');

      await leave();
      expect(openPanes()).toHaveLength(0);
      expect(toast()).toBe('');
      expect(pending.hasAny()).toBe(false);
    });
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

  it.each(['signed_out', 'setup_required', 'unknown'])(
    'can be closed and discarded when it opens with the session %s',
    async (state) => {
      const { goneItems, pending, session } = await setUp();

      session.set(state as SessionState);
      goneItems.report(MODEL, DELETED);
      await settle();
      expect(dialog()).toContain('Holds five cables.');

      press('Escape');
      await settle();
      expect(openPanes()).toHaveLength(0);

      goneItems.report(MODEL, DELETED);
      await settle();
      await click('Discard');
      expect(openPanes()).toHaveLength(0);
      expect(pending.hasAny()).toBe(false);
    },
  );

  it('opens again when asked for right after it was closed', async () => {
    const { goneItems } = await setUp();

    goneItems.report(MODEL, DELETED);
    await settle();
    press('Escape');
    goneItems.report(MODEL, DELETED);
    await settle();
    expect(openPanes()).toHaveLength(1);

    goneItems.report(MODEL, DELETED);
    await settle();
    expect(openPanes()).toHaveLength(1);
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
