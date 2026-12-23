import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import { PickList } from './pick-list';
import { openPickList } from './pick-list-surface';
import { PickListClosing, PickListCreate, PickListState, PickOption } from './pick-list-types';
import {
  activeText,
  cleanUpPage,
  find,
  openPanes,
  press,
  setUpSurfaces,
  settle,
} from './surface-testing';
import { Surfaces } from './surfaces';

const MATERIALS = options('PETG', 'PLA', 'ABS');

const COLLECTIONS = options(
  'Cables',
  'Crème',
  'Garden',
  'Kitchen',
  'Lab',
  'Office',
  'Spare',
  'Zoo',
);

function options(...names: string[]): PickOption<string>[] {
  return names.map((text) => ({ value: text, text }));
}

interface ListSetUp {
  chosen?: string;
  startAt?: string;
  searchable?: boolean;
  typeInstead?: (typed: string) => void;
  create?: PickListCreate;
  retry?: () => void;
  closing?: PickListClosing;
  phone?: boolean;
}

async function open(state: PickListState<string>, { phone, ...list }: ListSetUp = {}) {
  const page = await setUpSurfaces({ phone });
  const shown = signal(state);
  const ref = openPickList(TestBed.inject(Surfaces), {
    title: 'Material',
    origin: page.opener,
    state: shown,
    ...list,
  });

  await settle();

  return { ...page, ref, shown };
}

const ready = (all: PickOption<string>[]): PickListState<string> => ({
  status: 'ready',
  options: all,
});

async function type(text: string): Promise<void> {
  const field = find('[role="combobox"]') as HTMLInputElement;

  field.value = text;
  field.dispatchEvent(new Event('input'));
  await settle();
}

const rows = () =>
  [...document.querySelectorAll('[role="option"]')].map((row) => row.textContent?.trim());

afterEach(() => {
  vi.useRealTimers();
  cleanUpPage();
});

describe('a pick list', () => {
  it('starts on the current value and chooses with the keys', async () => {
    const { ref, opener } = await open(ready(MATERIALS), { chosen: 'PLA' });

    expect(activeText()).toBe('PLA');

    press('ArrowDown');
    await settle();
    expect(activeText()).toBe('ABS');

    press('Enter');
    await settle();
    await expect(ref.closed).resolves.toEqual({ picked: 'ABS' });
    expect(document.activeElement).toBe(opener);
  });

  it('keeps the old value with Escape', async () => {
    const { ref } = await open(ready(MATERIALS), { chosen: 'PLA' });

    press('ArrowDown');
    press('Escape');

    await expect(ref.closed).resolves.toBeUndefined();
  });

  it('can’t choose an unavailable option, but can reach it', async () => {
    await open(ready([{ value: 'a', text: 'Black A', unavailable: '18 g free' }, ...MATERIALS]));

    expect(activeText()).toContain('18 g free');

    press('Enter');
    find('[role="option"]').click();
    await settle();

    expect(openPanes()).toHaveLength(1);
  });

  it('has a search from 8 options', async () => {
    await open(ready(COLLECTIONS.slice(1)));
    expect(document.querySelector('[role="combobox"]')).toBeNull();
    cleanUpPage();

    await open(ready(COLLECTIONS));
    expect(document.activeElement).toBe(find('[role="combobox"]'));
  });

  it('finds any part of the name without capitals and accents', async () => {
    const { ref } = await open(ready(COLLECTIONS), { chosen: 'Lab' });

    expect(activeText()).toBe('Lab');

    await type('REM');
    expect(rows()).toEqual(['Crème']);

    press('Enter');
    await expect(ref.closed).resolves.toEqual({ picked: 'Crème' });
  });

  it('types a space in the search instead of choosing', async () => {
    await open(ready(COLLECTIONS));

    expect(press(' ').defaultPrevented).toBe(false);
    expect(openPanes()).toHaveLength(1);
  });

  it('offers to create what isn’t there, only where that makes sense', async () => {
    const create: PickListCreate = {
      nothingFound: (typed) => `No collection called ${typed}`,
      label: (typed) => `Create ${typed}`,
    };
    const { ref } = await open(ready(COLLECTIONS), { create });

    await type('Balcony');
    expect(rows()).toEqual(['Create Balcony']);

    press('Enter');
    await expect(ref.closed).resolves.toEqual({ created: 'Balcony' });
    cleanUpPage();

    await open(ready(COLLECTIONS));
    await type('Balcony');
    expect(rows()).toEqual([]);
  });

  it('says that it didn’t load, tries again in place and keeps the old value', async () => {
    const retry = vi.fn();
    const { shown } = await open({ status: 'failed', text: 'The spools didn’t load' }, { retry });

    (document.activeElement as HTMLElement).click();
    expect(retry).toHaveBeenCalledOnce();

    shown.set({ status: 'loading' });
    await settle();
    shown.set(ready(MATERIALS));
    await settle();

    expect(openPanes()).toHaveLength(1);
    expect(activeText()).toBe('PETG');
  });
});

describe('a pick list with a closing row', () => {
  it('closes before it runs the action of that row', async () => {
    const run = vi.fn(() => expect(openPanes()).toHaveLength(0));

    await open(ready(MATERIALS), {
      closing: { text: 'None fits.', detail: 'Samples aren’t offered.', actionLabel: 'Add', run },
    });
    [...document.querySelectorAll<HTMLElement>('app-pick-list button')]
      .find((button) => button.textContent?.includes('Add'))!
      .click();
    await settle();

    expect(run).toHaveBeenCalledOnce();
  });
});

describe('a pick list of a field to type in', () => {
  it('opens at a given place, has no search and hands over what is typed', async () => {
    const typeInstead = vi.fn();
    const { ref } = await open(ready(COLLECTIONS), {
      startAt: 'Lab',
      searchable: false,
      typeInstead,
    });

    expect(document.querySelector('[role="combobox"]')).toBeNull();
    expect(activeText()).toBe('Lab');

    press('G');
    press('Backspace');
    expect(typeInstead.mock.calls).toEqual([['G'], ['']]);

    press(' ');
    await expect(ref.closed).resolves.toEqual({ picked: 'Lab' });
  });
});

describe('a pick list with several choices', () => {
  it('marks the row that Enter ticks while the focus is in the search', async () => {
    await setUpSurfaces();

    const fixture = TestBed.createComponent(PickList<string>);
    const picked = vi.fn();

    fixture.componentRef.setInput('title', 'Collections');
    fixture.componentRef.setInput('multiple', true);
    fixture.componentRef.setInput('state', ready(COLLECTIONS));
    fixture.componentInstance.picked.subscribe(picked);
    document.querySelector('main')!.append(fixture.nativeElement);
    await settle();

    find('[role="combobox"]').focus();
    press('ArrowDown');
    await settle();

    const marked = document.querySelectorAll('[data-marked]');

    expect([...marked].map((row) => row.textContent?.trim())).toEqual(['Crème']);

    press('Enter');
    expect(picked).toHaveBeenCalledExactlyOnceWith('Crème');
  });
});

describe('a pick list that loads', () => {
  const skeleton = () => document.querySelectorAll('.skel').length > 0;

  const tryAgain = () => document.querySelector<HTMLElement>('app-pick-list button');

  async function openLoading(retry?: () => void) {
    vi.useFakeTimers();

    const page = await setUpSurfaces();
    const shown = signal<PickListState<string>>({ status: 'loading' });

    openPickList(TestBed.inject(Surfaces), {
      title: 'Spool',
      origin: page.opener,
      state: shown,
      retry,
    });
    TestBed.tick();

    return { shown };
  }

  async function pass(milliseconds: number): Promise<void> {
    TestBed.tick();
    await vi.advanceTimersByTimeAsync(milliseconds);
    TestBed.tick();
  }

  it('shows nothing for an answer within 300 ms', async () => {
    const { shown } = await openLoading();

    await pass(299);
    expect(skeleton()).toBe(false);

    shown.set(ready(MATERIALS));
    await pass(0);
    expect(activeText()).toBe('PETG');

    await pass(1_000);
    expect(skeleton()).toBe(false);
  });

  it('keeps the skeleton for 400 ms when the answer comes at 320 ms', async () => {
    const { shown } = await openLoading();

    await pass(320);
    expect(skeleton()).toBe(true);

    shown.set(ready(MATERIALS));
    await pass(379);
    expect(skeleton()).toBe(true);
    expect(rows()).toEqual([]);

    await pass(1);
    expect(skeleton()).toBe(false);
    expect(activeText()).toBe('PETG');
  });

  it('offers to try again after 10 s, and counts the time anew', async () => {
    const retry = vi.fn();
    const { shown } = await openLoading(retry);

    await pass(9_999);
    expect(tryAgain()).toBeNull();

    await pass(1);
    expect(skeleton()).toBe(true);

    tryAgain()!.focus();
    tryAgain()!.click();
    await pass(9_999);
    expect(retry).toHaveBeenCalledOnce();
    expect(tryAgain()).toBeNull();

    await pass(1);
    tryAgain()!.focus();
    shown.set(ready(MATERIALS));
    await pass(0);
    expect(activeText()).toBe('PETG');
  });

  it('counts as not loaded after 30 s, and still shows a late answer', async () => {
    const { shown } = await openLoading();

    await pass(29_999);
    expect(skeleton()).toBe(true);

    await pass(1);
    expect(skeleton()).toBe(false);
    expect(document.querySelector('[role="alert"]')).not.toBeNull();
    expect(document.activeElement).toBe(tryAgain());

    shown.set(ready(MATERIALS));
    await pass(0);
    expect(activeText()).toBe('PETG');
  });
});

describe('the closing row with the keyboard', () => {
  const closing = (run: () => void): PickListClosing => ({
    text: 'None fits.',
    detail: 'Samples aren’t offered.',
    actionLabel: 'Add',
    run,
  });

  const button = () => find('[data-closing-action]');

  it('comes after the last option with Arrow Down only', async () => {
    await open(ready(MATERIALS), { closing: closing(vi.fn()) });

    press('End');
    await settle();
    expect(activeText()).toBe('ABS');

    press('ArrowDown');
    await settle();
    expect(document.activeElement).toBe(button());

    press('ArrowUp');
    await settle();
    expect(activeText()).toBe('ABS');

    press('Home');
    await settle();
    expect(activeText()).toBe('PETG');

    press('ArrowUp');
    await settle();
    expect(activeText()).toBe('ABS');
  });

  it.each([
    ['ArrowDown', 'PETG'],
    ['Home', 'PETG'],
    ['End', 'ABS'],
  ])('leads back to the options with %s', async (key, option) => {
    await open(ready(MATERIALS), { closing: closing(vi.fn()) });
    press('End');
    press('ArrowDown');
    await settle();
    expect(document.activeElement).toBe(button());

    press(key);
    await settle();
    expect(activeText()).toBe(option);
  });

  it('is reached from the search, and leads back into it', async () => {
    await open(ready(COLLECTIONS), { closing: closing(vi.fn()) });

    press('End');
    await settle();
    expect(activeText()).toBe('Zoo');

    press('ArrowDown');
    await settle();
    expect(document.activeElement).toBe(button());

    press('ArrowUp');
    await settle();
    expect(document.activeElement).toBe(find('[role="combobox"]'));
    expect(activeText()).toBe('Zoo');
  });

  it.each(['ArrowUp', 'Home'])('leads back to a search without matches with %s', async (key) => {
    await open(ready(COLLECTIONS), { closing: closing(vi.fn()) });
    await type('Balcony');

    press('ArrowDown');
    await settle();
    expect(document.activeElement).toBe(button());

    press(key);
    await settle();
    expect(document.activeElement).toBe(find('[role="combobox"]'));
  });

  it('has the focus at once when there is nothing to choose', async () => {
    await open(ready([]), { closing: closing(vi.fn()) });

    expect(document.activeElement).toBe(button());
    // The browser turns this into a click, so the list must leave it alone.
    expect(press('Enter').defaultPrevented).toBe(false);
  });
});
