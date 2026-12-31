import { Signal, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router } from '@angular/router';

import { SurfaceHistory } from '../../shared/ui/surface/surface-history';
import { AiState } from '../ai/ai-state';
import { DemoState } from '../demo/demo-state';

import { SEARCH_SUGGESTIONS, SearchList } from './search-suggestions';
import { ShellSearch } from './shell-search';
import { ShellSearchField } from './shell-search-field';
import { Viewport } from './viewport';

describe('the search field', () => {
  const router = { url: '/', navigateByUrl: vi.fn(() => Promise.resolve(true)) };

  function setup({ isPhone = false } = {}) {
    const opened = vi.fn();
    const answers = signal(false);
    const release = vi.fn();
    const hold = vi.fn((_onBack: () => void) => release);
    const scrolled: string[] = [];

    Element.prototype.scrollIntoView = function (this: Element) {
      scrolled.push(this.id.split('-').pop()!);
    };

    const list = signal<SearchList>({
      hint: null,
      announcement: '',
      groups: [
        {
          label: 'Models',
          rows: [
            { id: 'spool', label: { text: 'Black B', ranges: [] } },
            { id: 'one', label: { text: 'One', ranges: [] }, run: opened },
            { id: 'two', label: { text: 'Two', ranges: [] }, run: vi.fn(), isDemo: true },
            { id: 'tag', label: { text: 'Cable', ranges: [] }, run: vi.fn(), leadsToList: true },
          ],
        },
      ],
    });

    TestBed.configureTestingModule({
      providers: [
        { provide: AiState, useValue: { answers } },
        { provide: Router, useValue: router },
        { provide: SurfaceHistory, useValue: { hold } },
        { provide: Viewport, useValue: { isPhone: signal(isPhone) } },
        { provide: DemoState, useValue: { showsMarks: signal(true) } },
        {
          provide: SEARCH_SUGGESTIONS,
          useValue: {
            list: list as Signal<SearchList>,
            opened: vi.fn(),
            typed: vi.fn(),
            searched: vi.fn(),
            resultsUrl: () => null,
            clearedUrl: () => null,
          },
        },
      ],
    });

    const fixture = TestBed.createComponent(ShellSearchField);
    const element = fixture.nativeElement as HTMLElement;
    const submitted: string[] = [];

    TestBed.inject(ShellSearch).submitted.subscribe((words) => submitted.push(words));
    fixture.detectChanges();

    const input = element.querySelector('input')!;
    const press = (key: string) => {
      input.dispatchEvent(new KeyboardEvent('keydown', { key, cancelable: true }));
      fixture.detectChanges();
    };
    const type = (words: string) => {
      input.value = words;
      input.dispatchEvent(new Event('input'));
      fixture.detectChanges();
    };
    const isOpen = () => input.getAttribute('aria-expanded') === 'true';
    const marked = () => input.getAttribute('aria-activedescendant')?.split('-').pop() ?? null;

    const options = () => [...element.querySelectorAll<HTMLElement>('[role="option"]')];

    return {
      answers,
      fixture,
      input,
      opened,
      submitted,
      press,
      type,
      isOpen,
      marked,
      options,
      hold,
      release,
      scrolled,
    };
  }

  it.each([
    { isPhone: false, ask: 'Search or ask about your models' },
    { isPhone: true, ask: 'Search or ask' },
  ])('offers asking only while answers are available (phone: $isPhone)', ({ isPhone, ask }) => {
    const { answers, fixture, input } = setup({ isPhone });

    expect(input.placeholder).toBe('Search your models');
    answers.set(true);
    fixture.detectChanges();
    expect(input.placeholder).toBe(ask);
    answers.set(false);
    fixture.detectChanges();
    expect(input.placeholder).toBe('Search your models');
  });

  it('searches on Enter while no row is marked', () => {
    const { type, press, submitted, opened, isOpen } = setup();

    type('one');
    press('Enter');

    expect(submitted).toEqual(['one']);
    expect(opened).not.toHaveBeenCalled();
    expect(isOpen()).toBe(false);
  });

  it('moves round the rows that can be chosen and opens the marked one', () => {
    const { type, press, marked, submitted, opened } = setup();

    type('o');

    expect(marked()).toBeNull();

    press('ArrowUp');

    expect(marked()).toBe('tag');

    press('ArrowUp');

    expect(marked()).toBe('two');

    press('ArrowDown');
    press('ArrowDown');

    expect(marked()).toBe('one');

    press('Enter');

    expect(opened).toHaveBeenCalled();
    expect(submitted).toEqual([]);
  });

  it('closes on Escape first, then clears', () => {
    const { type, press, isOpen } = setup();
    const search = TestBed.inject(ShellSearch);

    type('hook');
    press('Escape');

    expect(isOpen()).toBe(false);
    expect(search.text()).toBe('hook');

    press('Escape');

    expect(search.text()).toBe('');
  });

  it('scrolls the marked row into view, also when the arrow opened the list', () => {
    const { press, scrolled } = setup();

    press('ArrowUp');

    expect(scrolled).toEqual(['tag']);
  });

  it('closes on the Back of a phone and stays on the page', () => {
    const { type, isOpen, hold, release } = setup({ isPhone: true });

    type('o');

    expect(hold).toHaveBeenCalledTimes(1);

    router.navigateByUrl.mockClear();
    hold.mock.calls[0][0]();
    TestBed.tick();

    expect(isOpen()).toBe(false);
    expect(release).toHaveBeenCalled();
    expect(router.navigateByUrl).not.toHaveBeenCalled();
  });

  it('holds no step of the history on a computer', () => {
    const { type, hold } = setup();

    type('o');

    expect(hold).not.toHaveBeenCalled();
  });

  it('empties the field when a row leads to a list', () => {
    const { type, options } = setup();

    type('cable');
    options().at(-1)!.click();

    expect(TestBed.inject(ShellSearch).text()).toBe('');
  });

  it('marks a sample item among the suggestions, and only that one', () => {
    const { type, options } = setup();

    type('o');

    expect(options().map((option) => !!option.querySelector('app-status'))).toEqual([
      false,
      true,
      false,
    ]);
  });

  const cross = () => document.querySelector<HTMLButtonElement>('[aria-label="Clear"]')!;

  it('shows all models from the cross of a closed phone field, without opening the search', () => {
    const { type, press, isOpen } = setup({ isPhone: true });
    router.url = '/favourites';
    router.navigateByUrl.mockClear();
    type('sleeve');
    press('Enter');

    cross().click();

    expect(router.navigateByUrl).toHaveBeenCalledWith('/');
    expect(isOpen()).toBe(false);
    router.url = '/';
  });

  it('keeps the open search of a phone open when its words are cleared', () => {
    const { type, isOpen } = setup({ isPhone: true });
    router.navigateByUrl.mockClear();
    type('sleeve');

    cross().click();

    expect(router.navigateByUrl).not.toHaveBeenCalled();
    expect(isOpen()).toBe(true);
  });
});
