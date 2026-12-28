import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { WritableSignal, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';

import { AiState } from '../../../core/ai/ai-state';
import { Ask } from '../../../core/ai/ask';
import { LibraryStore } from '../data/library-store';
import { savedFilters } from '../data/library-testing';
import { LibrarySuggestions, SUGGEST_AFTER_MS } from './library-suggestions';

const SUGGESTIONS = '/api/v1/catalogue/suggestions';

const found = (name: string, spool: object | null = null) => ({
  spool,
  library: {
    models: [
      {
        model_id: name,
        name,
        is_demo: true,
        preview_file_id: null,
        reason: { field: 'name', text: name, ranges: [] },
      },
    ],
    tags: [],
    collections: [],
  },
});

describe('the suggestions of the search field', () => {
  afterEach(() => vi.useRealTimers());

  function setup(answers?: WritableSignal<boolean>, sample = false) {
    vi.useFakeTimers();
    const ask = vi.fn();

    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([]),
        { provide: Ask, useValue: { open: ask } },
        ...(answers ? [{ provide: AiState, useValue: { answers, sample: signal(sample) } }] : []),
      ],
    });

    const suggestions = TestBed.inject(LibrarySuggestions);
    const http = TestBed.inject(HttpTestingController);
    const asked = () => http.match((request) => request.url === SUGGESTIONS);
    const labels = () =>
      suggestions
        .list()
        .groups.flatMap((group) => group.rows)
        .map((row) => row.label.text);

    return { suggestions, http, asked, labels, ask };
  }

  it('asks only from an explicit question row or example', () => {
    const { suggestions, http, ask } = setup(signal(true));
    const words = 'Which version fit?';

    suggestions.typed(words);
    suggestions.searched(words);

    http.expectOne('/api/v1/library/recent-searches').flush(null);
    expect(ask).not.toHaveBeenCalled();

    const rows = () => suggestions.list().groups.flatMap((group) => group.rows);

    rows()
      .find((row) => row.id === 'ask-about')
      ?.run?.();
    expect(ask).toHaveBeenLastCalledWith(words);

    suggestions.typed('');
    rows()
      .find((row) => row.id === 'ask-example-0')
      ?.run?.();
    expect(ask).toHaveBeenLastCalledWith('What did I print last?');
  });

  it('opens every example the search field offers with demo data', () => {
    const { suggestions, http, ask } = setup(signal(true), true);

    suggestions.typed('');
    TestBed.tick();
    http
      .expectOne((request) => request.url === '/api/v1/catalogue/models')
      .flush({
        items: [
          {
            name: 'Split Ethernet sleeve',
            last_opened_at: '2026-01-15T17:00:00Z',
            revisions_with_file: 2,
            is_demo: true,
          },
        ],
        offset: 0,
        total: 1,
      });
    http
      .expectOne((request) => request.url === '/api/v1/printer/prints')
      .flush({
        items: [{ is_demo: false, spools: [{ colour_name: 'Orange', material: 'PLA' }] }],
      });

    const examples = suggestions
      .list()
      .groups.flatMap((group) => group.rows)
      .filter((row) => row.id.startsWith('ask-example-'));

    for (const example of examples) {
      example.run?.();
    }

    expect(ask.mock.calls.map(([question]) => question)).toEqual([
      'Which revision of Split Ethernet sleeve fits?',
      'What can I print with less than 50 g?',
      'Why can’t I fit this job?',
    ]);
  });

  it('uses the fallback when the sample model name is too long for the answer', () => {
    const { suggestions, http, labels } = setup(signal(true), true);
    const name = 'x'.repeat(110);

    suggestions.typed('');
    TestBed.tick();
    http
      .expectOne((request) => request.url === '/api/v1/catalogue/models')
      .flush({
        items: [
          {
            name,
            last_opened_at: '2026-01-15T17:00:00Z',
            revisions_with_file: 2,
            is_demo: true,
          },
        ],
        offset: 0,
        total: 1,
      });
    http.expectOne((request) => request.url === '/api/v1/printer/prints').flush({ items: [] });

    expect(labels()).toContain('What did I print last?');
    expect(labels()).not.toContain(`Which revision of ${name} fits?`);
  });

  it('takes away the Ask row and examples when answers become unavailable', () => {
    const answers = signal(true);
    const { suggestions, http, labels } = setup(answers);

    suggestions.typed('Which version fit?');
    expect(labels()).toContain('Ask AI about “Which version fit?”');

    answers.set(false);
    expect(labels()).toEqual(['Show all results for “Which version fit?”']);

    suggestions.typed('');
    expect(labels()).not.toContain('What did I print last?');
    http.expectNone('/api/v1/ai/questions');
    http.expectNone('/api/v1/printer/prints');
  });

  it('waits for the typing to stop and drops the answer of earlier words', () => {
    const { suggestions, asked, labels } = setup();

    suggestions.typed('sl');
    vi.advanceTimersByTime(SUGGEST_AFTER_MS - 1);

    expect(asked()).toHaveLength(0);

    vi.advanceTimersByTime(1);

    const [first] = asked();

    suggestions.typed('sleeve');
    vi.advanceTimersByTime(SUGGEST_AFTER_MS);

    expect(first.cancelled).toBe(true);

    asked()[0].flush(found('Sleeve'));

    expect(labels()).toContain('Sleeve');
  });

  it('still offers the search when the suggestions don’t load', () => {
    const { suggestions, asked } = setup();

    suggestions.typed('sleeve');
    vi.advanceTimersByTime(SUGGEST_AFTER_MS);
    asked()[0].flush(null, { status: 500, statusText: 'Failed' });

    const rows = suggestions.list().groups.flatMap((group) => group.rows);

    expect(rows.map((row) => row.searchFor)).toContain('sleeve');
  });

  it('opens the model page for a match on a part', () => {
    const { suggestions, asked } = setup();
    const opened = vi.spyOn(TestBed.inject(Router), 'navigateByUrl').mockResolvedValue(true);
    const answer = found('Sleeve');

    Object.assign(answer.library.models[0].reason, { field: 'part', part_id: 'p1' });

    suggestions.typed('clip');
    vi.advanceTimersByTime(SUGGEST_AFTER_MS);
    asked()[0].flush(answer);

    const rows = suggestions.list().groups.flatMap((group) => group.rows);

    rows.find((row) => row.label.text === 'Sleeve')!.run!();

    expect(opened).toHaveBeenCalledWith('/models/Sleeve');
  });

  it('keeps the filters of the list a search starts from', () => {
    const { suggestions } = setup();
    const target = (from: string) => suggestions.resultsUrl(from, 'hook')?.toString();

    expect(target('/favourites?material=PETG&shown=48')).toBe('/?material=PETG&fav=1&q=hook');
    expect(target('/filament?kind=PLA')).toBe('/?q=hook');
  });

  it('takes the filters of an unchanged saved search along', () => {
    const { suggestions, http } = setup();

    TestBed.inject(LibraryStore).open();
    TestBed.tick();
    http.expectOne('/api/v1/library/saved-searches').flush([
      {
        id: 's1',
        name: 'Black',
        version: 1,
        lost_filters: [],
        filters: savedFilters({ colours: ['Black'] }),
      },
    ]);

    expect(suggestions.resultsUrl('/searches/s1', 'hook')?.toString()).toBe(
      '/?colour=Black&q=hook',
    );
  });

  it('keeps the order of the list when a search is cleared', () => {
    const { suggestions } = setup();
    const target = (from: string) => suggestions.clearedUrl(from)?.toString();

    expect(target('/favourites?sort=-name&q=hook')).toBe('/?sort=-name&fav=1');
    expect(target('/models/a')).toBeUndefined();
  });

  it('keeps what a suggestion says about demo items, and reads out a whole spool code', () => {
    const { suggestions, asked } = setup();
    const spool = {
      spool: { spool_id: 'b', label: 'Black B', code: 'B-05' },
      is_demo: false,
      material: 'PLA',
      colour_name: 'Black',
      colour_hex: '#000000',
      net_g: '400',
      is_used_up: false,
    };

    suggestions.typed('b05');
    vi.advanceTimersByTime(SUGGEST_AFTER_MS);
    asked()[0].flush(found('Sleeve', spool));

    const rows = suggestions.list().groups.flatMap((group) => group.rows);
    const demo = rows.filter((row) => row.isDemo).map((row) => row.label.text);

    expect(demo).toEqual(['Sleeve']);
    expect(suggestions.list().announcement).toContain('Black B B-05');

    // Until the spool has a page its row only says what it is: nothing to click or to arrow to.
    const spoolRow = rows.find((row) => row.code === 'B-05')!;

    expect(spoolRow.run).toBeUndefined();
    expect(spoolRow.searchFor).toBeUndefined();
  });
});
