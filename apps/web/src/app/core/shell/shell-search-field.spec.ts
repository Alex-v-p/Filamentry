import { Signal, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router } from '@angular/router';

import { SEARCH_SUGGESTIONS, SearchList } from './search-suggestions';
import { ShellSearch } from './shell-search';
import { ShellSearchField } from './shell-search-field';

describe('the search field', () => {
  const router = { url: '/', navigateByUrl: vi.fn(() => Promise.resolve(true)) };

  function setup() {
    const opened = vi.fn();
    const list = signal<SearchList>({
      hint: null,
      announcement: '',
      groups: [
        {
          label: 'Models',
          rows: [
            { id: 'spool', label: { text: 'Black B', ranges: [] } },
            { id: 'one', label: { text: 'One', ranges: [] }, run: opened },
            { id: 'two', label: { text: 'Two', ranges: [] }, run: vi.fn() },
          ],
        },
      ],
    });

    TestBed.configureTestingModule({
      providers: [
        { provide: Router, useValue: router },
        {
          provide: SEARCH_SUGGESTIONS,
          useValue: {
            list: list as Signal<SearchList>,
            opened: vi.fn(),
            typed: vi.fn(),
            searched: vi.fn(),
            resultsUrl: () => null,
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

    return { opened, submitted, press, type, isOpen, marked };
  }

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

    expect(marked()).toBe('two');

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
});
