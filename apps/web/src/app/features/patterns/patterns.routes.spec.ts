/** The pattern pages lie outside the shell, and a new one still starts at the top. */
import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import { patternRoutes } from './patterns.routes';

@Component({ selector: 'app-empty', template: '' })
class Empty {}

afterEach(() => vi.restoreAllMocks());

it('starts a pattern page opened from another one at the top', async () => {
  let scrollY = 0;

  sessionStorage.clear();
  vi.spyOn(window, 'scrollTo').mockImplementation(((_: number, top: number) => {
    scrollY = top;
  }) as typeof window.scrollTo);
  Object.defineProperty(window, 'scrollY', { configurable: true, get: () => scrollY });

  // The real frame around the pages, with empty pages in it.
  const [frame] = patternRoutes;
  const pages = ['lists', 'surfaces'].map((path) => ({ path, component: Empty }));

  TestBed.configureTestingModule({
    providers: [provideRouter([{ ...frame, path: 'patterns', children: pages }])],
  });

  const harness = await RouterTestingHarness.create('/patterns/surfaces');

  scrollY = 5231;
  await harness.navigateByUrl('/patterns/lists');

  expect(scrollY).toBe(0);
});
