import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { savedFilters } from '../data/library-testing';
import { LibrarySuggestions, SUGGEST_AFTER_MS } from './library-suggestions';

const SUGGESTIONS = '/api/v1/catalogue/suggestions';

const found = (name: string) => ({
  spool: null,
  library: {
    models: [
      {
        model_id: name,
        name,
        is_demo: false,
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

  function setup() {
    vi.useFakeTimers();
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });

    const suggestions = TestBed.inject(LibrarySuggestions);
    const http = TestBed.inject(HttpTestingController);
    const asked = () => http.match((request) => request.url === SUGGESTIONS);
    const labels = () =>
      suggestions
        .list()
        .groups.flatMap((group) => group.rows)
        .map((row) => row.label.text);

    return { suggestions, http, asked, labels };
  }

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

  it('keeps the filters of the list a search starts from', () => {
    const { suggestions } = setup();
    const target = (from: string) => suggestions.resultsUrl(from, 'hook')?.toString();

    expect(target('/favourites?material=PETG&shown=48')).toBe('/?material=PETG&fav=1&q=hook');
    expect(target('/filament?kind=PLA')).toBe('/?q=hook');
  });

  it('takes the filters of an unchanged saved search along', () => {
    const { suggestions, http } = setup();

    suggestions.opened('');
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
});
