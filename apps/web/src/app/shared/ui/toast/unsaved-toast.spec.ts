import { Component, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, Routes } from '@angular/router';

import type { SessionState } from '../../../core/auth/session-store';
import { PendingSaves } from '../../../core/saves/pending-saves';
import { neverArrived } from '../../../core/saves/save-rules';
import { cleanUpPage, openPanes, setUpSurfaces, settle } from '../surface/surface-testing';
import { Toasts } from './toasts';
import { UnsavedToast } from './unsaved-toast';

@Component({ selector: 'app-test-page', template: '' })
class TestPage {}

/** A page that isn't loaded yet, as every page of the app is at first. */
const loadSlowly = () =>
  new Promise<typeof TestPage>((resolve) => setTimeout(() => resolve(TestPage), 20));

const ROUTES: Routes = [
  { path: 'library', component: TestPage },
  { path: 'settings', loadComponent: loadSlowly },
];

async function setUp({ phone = false } = {}) {
  const session = signal<SessionState>('signed_in');

  await setUpSurfaces({ session, phone, routes: ROUTES });
  TestBed.inject(UnsavedToast);

  const pending = TestBed.inject(PendingSaves);

  return {
    session,
    pending,
    toasts: TestBed.inject(Toasts),
    addUnsaved: async (name: string, opens: () => void = () => undefined) => {
      const reopen = vi.fn(() => {
        pending.take(name);
        opens();
      });

      pending.keep({
        id: name,
        name,
        title: name,
        about: 'New spool',
        reopen,
        contents: null,
        save: null,
        problem: neverArrived(),
        saved: () => undefined,
        released: () => undefined,
      });
      await settle();

      return reopen;
    },
  };
}

const shown = () => document.querySelector('app-toast span')?.textContent ?? '';

async function click(label: string, within = 'app-toast'): Promise<void> {
  const buttons = [...document.querySelectorAll<HTMLElement>(`${within} button`)];

  buttons
    .find(
      (button) =>
        button.textContent?.trim() === label || button.getAttribute('aria-label') === label,
    )!
    .click();
  await settle();
}

const dialogText = () => openPanes()[0]?.textContent ?? '';

afterEach(cleanUpPage);

describe('typed things that are not saved', () => {
  it('opens the form again, and is gone then', async () => {
    const { addUnsaved } = await setUp();
    const reopen = await addUnsaved('Black E');

    expect(shown()).toBe('Black E isn’t saved.');

    await click('Open again');
    expect(reopen).toHaveBeenCalledOnce();
    expect(shown()).toBe('');
  });

  it('steps aside for other messages and comes back', async () => {
    const { addUnsaved, toasts } = await setUp();

    await addUnsaved('Black E');
    toasts.error('Broken');
    await settle();
    expect(shown()).toBe('Broken');

    await click('Close');
    expect(shown()).toBe('Black E isn’t saved.');

    const undo = vi.fn();

    toasts.success('Fan guard archived', { action: { label: 'Undo', run: undo } });
    await settle();
    expect(shown()).toBe('Fan guard archived');

    await click('Undo');
    expect(undo).toHaveBeenCalledOnce();
    expect(shown()).toBe('Black E isn’t saved.');
  });

  it('counts from two on, and lists them', async () => {
    const { addUnsaved } = await setUp();

    await addUnsaved('Black E');

    const reopen = await addUnsaved('Black F');

    expect(shown()).toBe('2 things aren’t saved.');

    await click('Show');
    expect(dialogText()).toContain('Black E');

    await click('Open again: New spool, Black F', '.cdk-overlay-pane');
    expect(reopen).toHaveBeenCalledOnce();
    expect(shown()).toBe('Black E isn’t saved.');
  });

  it.each([false, true])('goes to the page of a form from the list (phone: %s)', async (phone) => {
    const { addUnsaved } = await setUp({ phone });
    const router = TestBed.inject(Router);

    router.setUpLocationChangeListener();
    await router.navigateByUrl('/library');
    await addUnsaved('Black E');
    await addUnsaved('Your settings', () => void router.navigateByUrl('/settings'));
    await click('Show');
    await click('Open again: New spool, Your settings', '.cdk-overlay-pane');

    await vi.waitFor(() => expect(router.url).toBe('/settings'));
    expect(openPanes()).toHaveLength(0);
  });

  it('asks before it is closed, naming everything', async () => {
    const { addUnsaved, pending } = await setUp();

    await addUnsaved('Black E');
    await addUnsaved('Black F');
    await click('Close');
    expect(dialogText()).toContain('Black E and Black F aren’t saved.');

    await click('Keep editing', '.cdk-overlay-pane');
    expect(shown()).toBe('2 things aren’t saved.');

    await click('Close');
    await click('Discard changes', '.cdk-overlay-pane');
    expect(shown()).toBe('');
    expect(pending.hasAny()).toBe(false);
  });

  it('names nothing on the sign-in page', async () => {
    const { addUnsaved, session } = await setUp();

    await addUnsaved('Black E');
    session.set('signed_out');
    await settle();
    expect(shown()).toBe('');

    session.set('signed_in');
    await settle();
    expect(shown()).toBe('Black E isn’t saved.');
  });
});
