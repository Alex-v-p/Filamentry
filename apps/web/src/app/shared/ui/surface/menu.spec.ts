import { Location } from '@angular/common';
import { Component, inject, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router } from '@angular/router';

import { PendingSaves } from '../../../core/saves/pending-saves';
import { SaveOutcomes } from '../../../core/saves/save-outcomes';
import { FakeLookUps, NO_CONNECTION, apiProblem } from '../../../core/saves/save-testing';
import { Toasts } from '../toast/toasts';
import { openMenu } from './menu-surface';
import { MenuEntry, MenuTickStep } from './menu-types';
import {
  TestText,
  cleanUpPage,
  find,
  openPanes,
  press,
  setUpSurfaces,
  settle,
} from './surface-testing';
import { injectSurface } from './open-surface';
import { openPickList } from './pick-list-surface';
import { Surfaces } from './surfaces';

@Component({ selector: 'app-test-page', template: '' })
class TestPage {}

let lookUps: FakeLookUps;

async function open(entries: readonly MenuEntry[], setUp: { phone?: boolean } = {}) {
  lookUps = new FakeLookUps();

  const page = await setUpSurfaces({
    ...setUp,
    providers: [{ provide: SaveOutcomes, useValue: lookUps }],
    routes: [{ path: 'activity', component: TestPage }],
  });

  openMenu(TestBed.inject(Surfaces), { title: 'More', origin: page.opener, entries });
  await settle();

  return page;
}

async function lookUp(answer: FakeLookUps['answer']): Promise<void> {
  lookUps.answer = answer;
  await TestBed.inject(PendingSaves).lookUpNow();
  await settle();
}

/** The row and its new state. */
const withoutKey = ([id, checked]: readonly unknown[]) => [id, checked];

const focused = () => (document.activeElement as HTMLElement | null)?.dataset['menuStop'];

afterEach(() => {
  vi.restoreAllMocks();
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

it('chooses a link with Space too, without scrolling the page', async () => {
  await open([{ text: 'Activity', link: '/activity' }]);

  expect(press(' ').defaultPrevented).toBe(true);
  await settle();

  expect(openPanes()).toHaveLength(0);
  expect(TestBed.inject(Location).path()).toBe('/activity');
});

it('groups the choices under their title, up to the next title or separator', async () => {
  await open([
    { group: 'Sort by' },
    { text: 'Name', chosen: true },
    { group: 'Show as' },
    { text: 'Grid', chosen: true },
    { text: 'List', chosen: false },
    'separator',
    { text: 'Select' },
  ]);

  const groups = [...document.querySelectorAll('[role="group"]')].map((group) => [
    document.getElementById(group.getAttribute('aria-labelledby')!)?.textContent,
    group.querySelectorAll('[data-menu-stop]').length,
  ]);

  expect(groups).toEqual([
    ['Sort by', 1],
    ['Show as', 2],
  ]);
  expect(find('[data-menu-stop="Select"]').closest('[role="group"]')).toBeNull();

  press('End');
  expect(focused()).toBe('Select');
});

describe('a step inside a menu', () => {
  function collections(save: MenuTickStep['save'], actions?: MenuTickStep['actions']) {
    const ticks = signal([
      { id: 'workshop', text: 'Workshop', checked: true },
      { id: 'apartment', text: 'Apartment', checked: false },
    ]);
    const step: MenuTickStep = {
      title: 'Add to a collection',
      ticks,
      save,
      actions,
      failed: (tick) => `${tick.text} isn’t changed.`,
    };

    return [{ text: 'Edit' }, { text: 'Add to a collection', step }];
  }

  async function openStep(save: MenuTickStep['save'] = async () => undefined, phone = false) {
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
    const save = vi.fn(async (_id: string, _checked: boolean, _key: string) => undefined);

    await openStep(save);
    vi.useFakeTimers();

    box('Apartment').click();
    box('Apartment').click();
    box('Apartment').click();
    vi.advanceTimersByTime(299);
    expect(save).not.toHaveBeenCalled();

    vi.advanceTimersByTime(1);
    expect(save.mock.calls.map(withoutKey)).toEqual([['apartment', true]]);
  });

  it('sends nothing when the tick is back where it was', async () => {
    const save = vi.fn(async (_id: string, _checked: boolean, _key: string) => undefined);

    await openStep(save);
    vi.useFakeTimers();

    box('Workshop').click();
    box('Workshop').click();
    vi.advanceTimersByTime(300);

    expect(save).not.toHaveBeenCalled();
  });

  it('saves a tick that was still waiting when the menu closes', async () => {
    const save = vi.fn(async (_id: string, _checked: boolean, _key: string) => undefined);

    await openStep(save);
    box('Apartment').click();
    document.body.click();

    expect(save.mock.calls.map(withoutKey)).toEqual([['apartment', true]]);
  });

  it('puts a tick back that didn’t save, says so and keeps the others', async () => {
    const save = vi.fn((id: string) =>
      id === 'apartment' ? Promise.reject(apiProblem('disk_full', 507)) : Promise.resolve(),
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

  it('reports ticks that fail after the menu closed in one toast, and tries them again', async () => {
    const save = vi.fn((_id: string, _checked: boolean): Promise<unknown> => {
      return Promise.reject(apiProblem('disk_full', 507));
    });

    await openStep(save);

    const error = vi.spyOn(TestBed.inject(Toasts), 'error');

    box('Workshop').click();
    box('Apartment').click();
    press('Escape');
    await settle();
    press('Escape');
    await settle();

    expect(openPanes()).toHaveLength(0);
    expect(error).toHaveBeenCalledOnce();

    const [text, options] = error.mock.calls[0];

    expect(text).toContain('Workshop');
    expect(text).toContain('Apartment');

    save.mockClear();
    save.mockResolvedValue(undefined);
    options?.action?.run();
    await settle();

    expect(save.mock.calls.map(withoutKey)).toEqual([
      ['workshop', false],
      ['apartment', true],
    ]);
    expect(error).toHaveBeenCalledOnce();
  });

  it('reports a tick that fails after an action of the step opened another step', async () => {
    const newCollection = { title: 'New collection', content: TestText };

    await open(
      collections(
        () => Promise.reject(apiProblem('disk_full', 507)),
        [{ text: 'New collection', step: newCollection }],
      ),
    );
    press('ArrowDown');
    (document.activeElement as HTMLElement).click();
    await settle();

    const error = vi.spyOn(TestBed.inject(Toasts), 'error');

    box('Apartment').click();
    find('[data-menu-stop="New collection"]').click();
    await settle();

    expect(error).toHaveBeenCalledOnce();
  });

  it('leaves a tick as it is without an answer, and takes it back when it never arrived', async () => {
    const save = vi.fn(() => Promise.reject(NO_CONNECTION));

    await openStep(save);
    box('Apartment').click();
    await vi.waitFor(() => expect(save).toHaveBeenCalledOnce());
    await settle();

    expect(box('Apartment').checked).toBe(true);
    expect(find('p[role="status"]').textContent).toContain('No answer. Checking what is saved.');

    await lookUp({ state: 'closed' });
    expect(box('Apartment').checked).toBe(false);
    expect(find('[role="alert"]').textContent).toContain('It didn’t reach the server.');
  });

  it('sends a tick that was tapped meanwhile after the look-up', async () => {
    const save = vi
      .fn((_id: string, _checked: boolean, _key: string): Promise<unknown> => Promise.resolve())
      .mockRejectedValueOnce(NO_CONNECTION);

    await openStep(save);
    box('Apartment').click();
    await vi.waitFor(() => expect(save).toHaveBeenCalledOnce());
    await settle();
    box('Apartment').click();
    document.body.click();
    await settle();
    expect(save).toHaveBeenCalledOnce();

    await lookUp({ state: 'done' });
    expect(save.mock.calls.map(withoutKey)).toEqual([
      ['apartment', true],
      ['apartment', false],
    ]);
  });

  it('reports a tick in a toast when it turns out to be refused after the menu closed', async () => {
    await openStep(() => Promise.reject(NO_CONNECTION));

    const error = vi.spyOn(TestBed.inject(Toasts), 'error');

    box('Apartment').click();
    document.body.click();
    await settle();
    expect(error).not.toHaveBeenCalled();

    await lookUp({ state: 'closed' });
    expect(error).toHaveBeenCalledOnce();
  });

  it('opened again during a save, shows the new state and the failure in its row', async () => {
    let refuse!: (reason: Error) => void;

    await openStep(() => new Promise((_, reject) => (refuse = reject)));

    const error = vi.spyOn(TestBed.inject(Toasts), 'error');

    box('Apartment').click();
    press('Escape');
    await settle();
    (document.activeElement as HTMLElement).click();
    await settle();
    expect(box('Apartment').checked).toBe(true);

    refuse(apiProblem('disk_full', 507));
    await settle();
    expect(box('Apartment').checked).toBe(false);
    expect(find('[role="alert"]').textContent).toContain('Apartment');
    expect(error).not.toHaveBeenCalled();
  });
});

@Component({
  selector: 'app-test-dates',
  template: `
    <button #from type="button" class="from" (click)="choose(from)">From</button>
    <input class="to" />
    <button type="button" class="show" (click)="menu.close()">Show results</button>
  `,
})
class TestDates {
  readonly menu = injectSurface();

  private readonly surfaces = inject(Surfaces);

  choose(origin: HTMLElement): void {
    openPickList(this.surfaces, {
      title: 'From',
      origin,
      state: signal({ status: 'ready' as const, options: [{ value: 5, text: 'Mon 5 Jan' }] }),
    });
  }
}

describe('a step with fields inside a menu', () => {
  async function openDates(phone = false) {
    const page = await open(
      [
        { text: 'Any time', chosen: true },
        { text: 'Choose dates', step: { title: 'Choose dates', content: TestDates } },
      ],
      { phone },
    );

    press('End');
    (document.activeElement as HTMLElement).click();
    await settle();

    return page;
  }

  it.each([false, true])(
    'Escape closes the list on top, then the step, then the menu (phone: %s)',
    async (phone) => {
      const { opener } = await openDates(phone);

      expect(focused()).toBe('');

      find('.from').focus();
      find('.from').click();
      await settle();
      expect(openPanes()).toHaveLength(2);

      press('Escape');
      await settle();
      expect(openPanes()).toHaveLength(1);
      expect(document.activeElement).toBe(find('.from'));

      press('Escape');
      await settle();
      expect(focused()).toBe('Choose dates');

      press('Escape');
      await settle();
      expect(openPanes()).toHaveLength(0);
      expect(document.activeElement).toBe(opener);
    },
  );

  it('leaves the keys to its fields, and Tab goes round inside', async () => {
    await openDates();

    find('.to').focus();
    expect(press('ArrowDown').defaultPrevented).toBe(false);
    expect(press('c').defaultPrevented).toBe(false);
    press('Tab');
    expect(document.activeElement).toBe(find('.to'));
    expect(openPanes()).toHaveLength(1);

    const anchors = [...find('app-menu').querySelectorAll<HTMLElement>('.cdk-focus-trap-anchor')];

    anchors.at(-1)!.focus();
    expect(focused()).toBe('');
  });

  it('closes the whole menu from its own button', async () => {
    const { opener } = await openDates();

    find('.show').click();
    await settle();

    expect(openPanes()).toHaveLength(0);
    expect(document.activeElement).toBe(opener);
  });
});
