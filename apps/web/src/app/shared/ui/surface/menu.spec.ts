import { Location } from '@angular/common';
import { Component, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router } from '@angular/router';

import { openMenu } from './menu-surface';
import { MenuEntry, MenuStep } from './menu-types';
import { cleanUpPage, find, openPanes, press, setUpSurfaces, settle } from './surface-testing';
import { Surfaces } from './surfaces';

@Component({ selector: 'app-test-page', template: '' })
class TestPage {}

async function open(entries: readonly MenuEntry[], setUp: { phone?: boolean } = {}) {
  const page = await setUpSurfaces({
    ...setUp,
    routes: [{ path: 'activity', component: TestPage }],
  });

  openMenu(TestBed.inject(Surfaces), { title: 'More', origin: page.opener, entries });
  await settle();

  return page;
}

const focused = () => (document.activeElement as HTMLElement | null)?.dataset['menuStop'];

afterEach(() => {
  vi.useRealTimers();
  cleanUpPage();
});

describe('a menu', () => {
  it('starts on its first item and follows the arrow keys over separators and titles', async () => {
    await open([{ group: 'Model' }, { text: 'Edit' }, 'separator', { text: 'Archive' }]);
    expect(focused()).toBe('Edit');

    press('ArrowDown');
    expect(focused()).toBe('Archive');

    press('ArrowDown');
    expect(focused()).toBe('Edit');

    press('a');
    expect(focused()).toBe('Archive');
  });

  it('starts on the current choice', async () => {
    await open([
      { text: 'Recently added', chosen: false },
      { text: 'Name, A to Z', chosen: true },
    ]);

    expect(focused()).toBe('Name, A to Z');
  });

  it('runs an item after closing, with the focus back on its button', async () => {
    let focusedAtRun: Element | null = null;
    const { opener } = await open([
      { text: 'Archive', run: () => (focusedAtRun = document.activeElement) },
    ]);

    find('[data-menu-stop]').click();
    await settle();

    expect(openPanes()).toHaveLength(0);
    expect(focusedAtRun).toBe(opener);
  });

  it('stays open on an item that can’t be used, which has the focus and a reason', async () => {
    const run = vi.fn();

    await open([
      { text: 'Archive', unavailable: 'It’s in your plan.', run },
      { group: 'Can’t reach Filamentry' },
      { text: 'Edit', unavailable: true, run },
    ]);

    for (const item of document.querySelectorAll<HTMLElement>('[data-menu-stop]')) {
      item.focus();
      item.click();

      expect(document.activeElement).toBe(item);
      expect(item.getAttribute('aria-disabled')).toBe('true');
    }

    const reasons = [...document.querySelectorAll('[aria-describedby]')].map(
      (item) => document.getElementById(item.getAttribute('aria-describedby')!)?.textContent,
    );

    expect(reasons).toEqual(['It’s in your plan.', 'Can’t reach Filamentry']);
    expect(run).not.toHaveBeenCalled();
    expect(openPanes()).toHaveLength(1);
  });

  it('goes to the address of a link, and one Back returns from it on a phone', async () => {
    await open([{ text: 'Activity', link: '/activity' }], { phone: true });
    TestBed.inject(Router).initialNavigation();

    find('[data-menu-stop]').click();
    await settle();

    const location = TestBed.inject(Location);

    expect(location.path()).toBe('/activity');

    location.back();
    await settle();
    expect(location.path()).toBe('');
  });
});

describe('a step inside a menu', () => {
  function collections(save: MenuStep['save']) {
    const ticks = signal([
      { id: 'workshop', text: 'Workshop', checked: true },
      { id: 'apartment', text: 'Apartment', checked: false },
    ]);
    const step: MenuStep = {
      title: 'Add to a collection',
      ticks,
      save,
      failed: (tick) => `${tick.text} isn’t changed.`,
    };

    return [{ text: 'Edit' }, { text: 'Add to a collection', step }];
  }

  async function openStep(save: MenuStep['save'] = async () => undefined, phone = false) {
    const page = await open(collections(save), { phone });

    press('ArrowDown');
    (document.activeElement as HTMLElement).click();
    await settle();

    return page;
  }

  const box = (name: string) => find(`[data-menu-stop="${name}"]`) as HTMLInputElement;

  it('starts on Back; Escape goes one step back and then closes', async () => {
    const { opener } = await openStep();

    expect(focused()).toBe('');

    press('Escape');
    await settle();
    expect(focused()).toBe('Add to a collection');

    press('Escape');
    await settle();
    expect(openPanes()).toHaveLength(0);
    expect(document.activeElement).toBe(opener);
  });

  it('goes one step back with Back on a phone', async () => {
    await openStep(undefined, true);

    TestBed.inject(Location).back();
    await settle();
    expect(focused()).toBe('Add to a collection');

    TestBed.inject(Location).back();
    await settle();
    expect(openPanes()).toHaveLength(0);
  });

  it('closes everything with a click outside', async () => {
    await openStep();

    document.body.click();
    await settle();

    expect(openPanes()).toHaveLength(0);
  });

  it('saves only the last of quick ticks, after 300 ms', async () => {
    const save = vi.fn(async () => undefined);

    await openStep(save);
    vi.useFakeTimers();

    box('Apartment').click();
    box('Apartment').click();
    box('Apartment').click();
    vi.advanceTimersByTime(299);
    expect(save).not.toHaveBeenCalled();

    vi.advanceTimersByTime(1);
    expect(save.mock.calls).toEqual([['apartment', true]]);
  });

  it('sends nothing when the tick is back where it was', async () => {
    const save = vi.fn(async () => undefined);

    await openStep(save);
    vi.useFakeTimers();

    box('Workshop').click();
    box('Workshop').click();
    vi.advanceTimersByTime(300);

    expect(save).not.toHaveBeenCalled();
  });

  it('saves a tick that was still waiting when the menu closes', async () => {
    const save = vi.fn(async () => undefined);

    await openStep(save);
    box('Apartment').click();
    document.body.click();

    expect(save.mock.calls).toEqual([['apartment', true]]);
  });

  it('puts a tick back that didn’t save, says so and keeps the others', async () => {
    const save = vi.fn((id: string) =>
      id === 'apartment' ? Promise.reject(new Error('no answer')) : Promise.resolve(),
    );

    await openStep(save);
    vi.useFakeTimers();
    box('Workshop').click();
    box('Apartment').click();
    await vi.advanceTimersByTimeAsync(300);
    vi.useRealTimers();
    await settle();

    expect(box('Apartment').checked).toBe(false);
    expect(find('[role="alert"]').textContent).toContain('Apartment');
    expect(box('Workshop').checked).toBe(false);
  });
});
