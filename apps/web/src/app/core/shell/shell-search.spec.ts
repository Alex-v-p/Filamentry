import { TestBed } from '@angular/core/testing';
import { Router } from '@angular/router';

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
});
