import { TestBed } from '@angular/core/testing';
import { Router, UrlTree } from '@angular/router';

import { SEARCH_SUGGESTIONS } from './search-suggestions';
import { ShellSearch } from './shell-search';

describe('ShellSearch', () => {
  const router = { url: '/filament', navigateByUrl: vi.fn(() => Promise.resolve(true)) };

  beforeEach(() => {
    router.navigateByUrl.mockClear();
    TestBed.configureTestingModule({ providers: [{ provide: Router, useValue: router }] });
  });

  it('opens the library when a search starts elsewhere', () => {
    const search = TestBed.inject(ShellSearch);
    const submitted: string[] = [];

    search.submitted.subscribe((text) => submitted.push(text));
    search.setText('sleeve');
    search.submit();

    expect(router.navigateByUrl).toHaveBeenCalledWith('/');
    expect(submitted).toEqual(['sleeve']);
  });

  it('keeps a search for a library that only appears afterwards, and gives it once', () => {
    const search = TestBed.inject(ShellSearch);
    const first: string[] = [];
    const second: string[] = [];

    search.setText('hook');
    search.submit();
    search.submitted.subscribe((text) => first.push(text)).unsubscribe();
    search.submitted.subscribe((text) => second.push(text));

    expect(first).toEqual(['hook']);
    expect(second).toEqual([]);
  });

  it('goes where the source says, which already holds the words', () => {
    const target = {} as UrlTree;
    const searched = vi.fn();

    TestBed.overrideProvider(SEARCH_SUGGESTIONS, {
      useValue: { searched, resultsUrl: () => target },
    });

    const search = TestBed.inject(ShellSearch);
    const submitted: string[] = [];

    search.submitted.subscribe((text) => submitted.push(text));
    search.setText('hook ');
    search.submit();

    expect(router.navigateByUrl).toHaveBeenCalledWith(target);
    expect(searched).toHaveBeenCalledWith('hook');
    expect(submitted).toEqual([]);
  });

  it('focuses a field that only appears after going to the library', () => {
    vi.useFakeTimers();
    const search = TestBed.inject(ShellSearch);
    const field = document.body.appendChild(document.createElement('input'));

    search.focus();
    search.register(field);
    vi.runAllTimers();

    expect(document.activeElement).toBe(field);

    field.remove();
    vi.useRealTimers();
  });

  it.each(['/models/a', '/filament', '/favourites', '/searches/s1'])(
    'shows all models when the search is cleared on %s, without changing that page',
    async (url) => {
      const search = TestBed.inject(ShellSearch);
      const cleared = vi.fn();

      router.url = url;
      search.cleared.subscribe(cleared);
      search.setText('sleeve');
      await search.showAllModels();

      expect(search.text()).toBe('');
      expect(router.navigateByUrl).toHaveBeenCalledWith('/');
      expect(cleared).not.toHaveBeenCalled();
      router.url = '/filament';
    },
  );

  it('only tells the page when the search is cleared on all models', async () => {
    const search = TestBed.inject(ShellSearch);
    const cleared = vi.fn();

    router.url = '/?q=sleeve';
    search.cleared.subscribe(cleared);
    await search.showAllModels();

    expect(cleared).toHaveBeenCalled();
    expect(router.navigateByUrl).not.toHaveBeenCalled();
    router.url = '/filament';
  });
});
