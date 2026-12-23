import { Location } from '@angular/common';
import { Component, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import { SessionState } from '../../../core/auth/session-store';
import { UnsavedChanges, leavePageGuard, protectChanges } from './leave-page';
import {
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

  it('lets the browser ask when the tab closes, only with changes', async () => {
    await onSettings();

    const closeTab = () => {
      const event = new Event('beforeunload', { cancelable: true });

      window.dispatchEvent(event);

      return event.defaultPrevented;
    };

    expect(closeTab()).toBe(false);

    minutes.set('15');
    expect(closeTab()).toBe(true);
  });
});
