import { Location } from '@angular/common';
import { Component, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import { SessionState } from '../../../core/auth/session-store';
import { UnsavedChanges, leavePageGuard, protectChanges } from './leave-page';
import type { OpenSurface } from './open-surface';
import {
  TestForm,
  TestText,
  cleanUpPage,
  find,
  openPanes,
  press,
  setUpSurfaces,
  settle,
} from './surface-testing';
import { Surfaces } from './surfaces';

const minutes = signal('10');

const session = signal<SessionState>('signed_in');

@Component({ selector: 'app-test-settings', template: `<input class="minutes" />` })
class SettingsPage {
  constructor() {
    protectChanges(() => (minutes() === '10' ? null : 'You changed the time to swap a plate.'));
  }
}

@Component({ selector: 'app-test-library', template: `Library` })
class LibraryPage {}

async function onSettings(phone = false) {
  await setUpSurfaces({
    phone,
    session: session.asReadonly(),
    routes: [
      { path: '', pathMatch: 'full', component: LibraryPage },
      { path: 'library', component: LibraryPage },
      { path: 'settings', component: SettingsPage, canDeactivate: [leavePageGuard] },
    ],
  });
  minutes.set('10');
  session.set('signed_in');

  const harness = await RouterTestingHarness.create();

  TestBed.inject(Router).initialNavigation();
  await settle();
  await harness.navigateByUrl('/library');
  await harness.navigateByUrl('/settings');

  // Attached, because only then it can have the focus.
  document.body.append(harness.fixture.nativeElement);
  find('.minutes').focus();

  const leave = async () => {
    const left = TestBed.inject(Router).navigateByUrl('/library');

    await settle();

    return left;
  };

  return { leave, path: () => TestBed.inject(Location).path() };
}

const buttons = () => [...document.querySelectorAll<HTMLElement>('[data-surface-buttons] button')];

const discard = () => buttons().find((button) => button.textContent?.includes('Discard'))!;

/** Tells whether the browser would ask first. */
function closeTab(): boolean {
  const event = new Event('beforeunload', { cancelable: true });

  window.dispatchEvent(event);

  return event.defaultPrevented;
}

afterEach(cleanUpPage);

describe('leaving a page with changes', () => {
  it('does not ask without changes, also after putting the old value back', async () => {
    const { leave, path } = await onSettings();

    minutes.set('15');
    minutes.set('10');
    void leave();
    await settle();

    expect(openPanes()).toHaveLength(0);
    expect(path()).toBe('/library');
  });

  it('starts on Keep editing, which stays and goes back to the last field', async () => {
    const { leave, path } = await onSettings();

    minutes.set('15');
    void leave();
    await settle();
    expect(document.activeElement?.textContent).toContain('Keep editing');

    document.body.click();
    await settle();
    expect(openPanes()).toHaveLength(1);

    press('Escape');
    await settle();
    expect(openPanes()).toHaveLength(0);
    expect(path()).toBe('/settings');
    expect(document.activeElement).toBe(find('.minutes'));
  });

  it('goes on after Discard changes', async () => {
    const { leave, path } = await onSettings();

    minutes.set('15');
    void leave();
    await settle();
    discard().click();
    await settle();

    expect(openPanes()).toHaveLength(0);
    expect(path()).toBe('/library');
  });

  it.each([false, true])(
    'asks for Back too, and a second Back keeps editing (phone: %s)',
    async (phone) => {
      const { path } = await onSettings(phone);
      const location = TestBed.inject(Location);

      minutes.set('15');
      location.back();
      await settle();
      expect(openPanes()).toHaveLength(1);

      location.back();
      await settle();
      expect(openPanes()).toHaveLength(0);
      expect(path()).toBe('/settings');

      // Refusing Back must not write this page over the one before it.
      minutes.set('10');
      location.back();
      await settle();
      expect(path()).toBe('/library');
    },
  );

  it('comes back to the right page when Back is refused after a link inside a sheet', async () => {
    const { path } = await onSettings(true);
    const location = TestBed.inject(Location);

    await TestBed.inject(Router).navigateByUrl('/library');
    TestBed.inject(Surfaces).open(TestText, { kind: 'menu', title: 'More' });
    await settle();
    await TestBed.inject(Router).navigateByUrl('/settings');
    await settle();

    minutes.set('15');
    location.back();
    await settle();
    press('Escape');
    await settle();
    expect(path()).toBe('/settings');

    minutes.set('10');
    location.back();
    await settle();
    expect(path()).toBe('/library');
  });

  it('comes back to the right page when Back is refused after a link in two surfaces', async () => {
    const { path } = await onSettings(true);
    const location = TestBed.inject(Location);
    const surfaces = TestBed.inject(Surfaces);

    await TestBed.inject(Router).navigateByUrl('/library');
    surfaces.open(TestForm, { kind: 'drawer', title: 'Weigh' });
    await settle();
    surfaces.open(TestText, { kind: 'list', title: 'Material', origin: find('.field') });
    await settle();
    void TestBed.inject(Router).navigateByUrl('/settings');
    await settle();
    await settle();
    expect(path()).toBe('/settings');

    minutes.set('15');
    location.back();
    await settle();
    press('Escape');
    await settle();
    expect(path()).toBe('/settings');

    minutes.set('10');
    location.back();
    await settle();
    expect(path()).toBe('/library');
  });

  it('lets the page go without asking once the session has ended', async () => {
    const { leave, path } = await onSettings();

    minutes.set('15');
    session.set('signed_out');
    void leave();
    await settle();

    expect(openPanes()).toHaveLength(0);
    expect(path()).toBe('/library');
  });

  it('asks once when a page and the page inside it both have the guard', async () => {
    const { leave, path } = await onSettings();

    minutes.set('15');

    const guards = TestBed.inject(UnsavedChanges);
    const navigation = 1_000;
    const answers = [guards.confirmLeaving(navigation), guards.confirmLeaving(navigation)];

    await settle();
    expect(openPanes()).toHaveLength(1);
    discard().click();
    await settle();
    expect(await Promise.all(answers)).toEqual([true, true]);
    expect(await guards.confirmLeaving(navigation)).toBe(true);

    minutes.set('10');
    void leave();
    await settle();
    expect(path()).toBe('/library');
  });

  it('offers a third choice, which puts nothing back', async () => {
    await setUpSurfaces();

    const guards = TestBed.inject(UnsavedChanges);
    const discardChanges = vi.fn();
    const save = vi.fn(() => true);

    guards.register({
      sentence: () => 'The figures aren’t saved.',
      lastField: () => null,
      discard: discardChanges,
      extraChoice: { label: 'Save figures', run: save },
    });

    const answer = guards.confirmLeaving();

    await settle();
    buttons()
      .find((button) => button.textContent?.includes('Save figures'))!
      .click();
    await settle();

    expect(await answer).toBe(true);
    expect(save).toHaveBeenCalledOnce();
    expect(discardChanges).not.toHaveBeenCalled();
  });

  it('asks in a dialog for changes in a box that is not on the screen', async () => {
    await setUpSurfaces();

    const guards = TestBed.inject(UnsavedChanges);
    const offScreen = {} as OpenSurface;

    guards.register({
      sentence: () => 'You haven’t saved this weight.',
      lastField: () => null,
      surface: offScreen,
      ask: () => {
        throw new Error('It has nowhere to ask.');
      },
    });

    void guards.confirmLeaving();
    await settle();

    // Refusing without a word would leave the owner stuck on the page.
    expect(discard()).toBeDefined();
  });

  it('lets the browser ask when the tab closes, only with changes', async () => {
    await onSettings();

    expect(closeTab()).toBe(false);

    minutes.set('15');
    expect(closeTab()).toBe(true);
  });
});

describe.each([false, true])('leaving with changes in a drawer (phone: %s)', (phone) => {
  async function onChangedDrawer() {
    const page = await onSettings(phone);

    TestBed.inject(Surfaces).open(TestForm, { kind: 'drawer', title: 'Weigh' });
    await settle();

    const field = find('.weight') as HTMLInputElement;

    field.focus();
    field.value = '360';
    field.dispatchEvent(new Event('input'));
    await settle();

    return { ...page, field };
  }

  it('asks in the drawer after a link, and keeps everything typed', async () => {
    const { leave, path, field } = await onChangedDrawer();

    void leave();
    await settle();
    expect(openPanes()).toHaveLength(1);
    expect(document.activeElement).toBe(find('[data-surface-keep]'));

    find('[data-surface-keep]').click();
    await settle();
    expect(path()).toBe('/settings');
    expect(document.activeElement).toBe(field);
    expect(field.value).toBe('360');

    TestBed.inject(Location).back();
    await settle();
    expect(find('[data-surface-keep]')).toBeTruthy();
    expect(path()).toBe('/settings');
  });

  it('goes on after Discard', async () => {
    const { leave, path } = await onChangedDrawer();

    void leave();
    await settle();
    discard().click();
    await settle();

    expect(openPanes()).toHaveLength(0);
    expect(path()).toBe('/library');
  });

  it('keeps editing on Back while the question stands', async () => {
    const { leave, path, field } = await onChangedDrawer();

    void leave();
    await settle();
    TestBed.inject(Location).back();
    await settle();

    expect(path()).toBe('/settings');
    expect(document.activeElement).toBe(field);
    expect(document.querySelector('[data-surface-keep]')).toBeNull();
  });

  it('asks for the drawer first and then for the page', async () => {
    const { leave, path } = await onChangedDrawer();

    minutes.set('15');
    void leave();
    await settle();
    discard().click();
    await settle();
    expect(openPanes()).toHaveLength(1);
    expect(path()).toBe('/settings');

    discard().click();
    await settle();
    expect(path()).toBe('/library');
  });

  it('stays while the drawer is saving', async () => {
    const { leave, path } = await onSettings(phone);
    const ref = TestBed.inject(Surfaces).open(TestForm, { kind: 'drawer', title: 'Weigh' });

    await settle();

    const field = find('.weight') as HTMLInputElement;

    field.value = '360';
    field.dispatchEvent(new Event('input'));
    ref.setSaving(true);
    void leave();
    await settle();

    expect(openPanes()).toHaveLength(1);
    expect(path()).toBe('/settings');
    ref.setSaving(false);
  });

  it('lets the browser ask when the tab closes', async () => {
    await onChangedDrawer();

    expect(closeTab()).toBe(true);
  });
});

describe('a third choice that takes a while', () => {
  /** A save that answers when the test says so. */
  function slowSave() {
    let answer!: (mayLeave: boolean) => void;
    let fail!: (error: Error) => void;
    const result = new Promise<boolean>((resolve, reject) => {
      answer = resolve;
      fail = reject;
    });
    const run = vi.fn(() => result);

    return { run, answer: (mayLeave: boolean) => answer(mayLeave), fail: () => fail(new Error()) };
  }

  const button = (text: string) =>
    buttons().find((candidate) => candidate.textContent?.includes(text))!;

  async function askOnPage() {
    await setUpSurfaces();

    const guards = TestBed.inject(UnsavedChanges);
    const save = slowSave();

    guards.register({
      sentence: () => 'The figures aren’t saved.',
      lastField: () => null,
      extraChoice: { label: 'Save figures', run: save.run },
    });

    const answer = guards.confirmLeaving();

    await settle();

    return { guards, save, answer };
  }

  it('runs once, and nothing else answers meanwhile', async () => {
    const { guards, save, answer } = await askOnPage();

    button('Save figures').click();
    await settle();
    button('Saving').click();
    button('Discard').click();
    button('Keep editing').click();
    press('Escape');
    expect(await guards.confirmLeaving()).toBe(false);
    await settle();

    expect(save.run).toHaveBeenCalledOnce();
    expect(openPanes()).toHaveLength(1);

    save.answer(true);
    expect(await answer).toBe(true);
  });

  it('stays when the save fails', async () => {
    const { save, answer } = await askOnPage();

    button('Save figures').click();
    save.fail();

    expect(await answer).toBe(false);
  });
});
