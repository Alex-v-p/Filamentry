import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import { openPickList } from './pick-list-surface';
import { PickListCreate, PickListState, PickOption } from './pick-list-types';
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
  create?: PickListCreate;
  retry?: () => void;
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

  it('shows rows only after 300 ms of loading, and focuses the list when it is there', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });

    const page = await openWithFakeTimers();
    const skeleton = () => document.querySelectorAll('.skel').length;

    expect(skeleton()).toBe(0);

    await vi.advanceTimersByTimeAsync(300);
    TestBed.tick();
    expect(skeleton()).toBeGreaterThan(0);

    vi.useRealTimers();
    page.shown.set(ready(MATERIALS));
    await settle();
    expect(activeText()).toBe('PETG');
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

async function openWithFakeTimers() {
  const page = await setUpSurfaces();
  const shown = signal<PickListState<string>>({ status: 'loading' });

  openPickList(TestBed.inject(Surfaces), {
    title: 'Material',
    origin: page.opener,
    state: shown,
  });
  TestBed.tick();

  return { shown };
}
