/** The pattern pages lie outside the shell, and a new one still starts at the top. */
import { Component, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import { SessionState, SessionStore } from '../../core/auth/session-store';
import { patternRoutes } from './patterns.routes';

@Component({ selector: 'app-empty', template: '' })
class Empty {}

afterEach(() => vi.restoreAllMocks());

/** The real frame around the pages, with empty pages in it. */
async function openPatterns(path: string, state: SessionState) {
  const [frame] = patternRoutes;
  const pages = ['lists', 'surfaces'].map((page) => ({ path: page, component: Empty }));
  const session = signal(state);

  TestBed.configureTestingModule({
    providers: [
      provideRouter([
        { ...frame, path: 'patterns', children: pages },
        { path: 'sign-in', component: Empty },
      ]),
      { provide: SessionStore, useValue: { state: session } },
    ],
  });

  return { harness: await RouterTestingHarness.create(path), session };
}

it('starts a pattern page opened from another one at the top', async () => {
  let scrollY = 0;

  sessionStorage.clear();
  vi.spyOn(window, 'scrollTo').mockImplementation(((_: number, top: number) => {
    scrollY = top;
  }) as typeof window.scrollTo);
  Object.defineProperty(window, 'scrollY', { configurable: true, get: () => scrollY });

  const { harness } = await openPatterns('/patterns/surfaces', 'signed_out');

  scrollY = 5231;
  await harness.navigateByUrl('/patterns/lists');

  expect(scrollY).toBe(0);
});

it('leaves a page that was open signed in when the owner signs out elsewhere', async () => {
  const { harness, session } = await openPatterns('/patterns/surfaces', 'signed_in');

  session.set('signed_out');
  await harness.fixture.whenStable();

  expect(TestBed.inject(Router).url).toBe('/sign-in?returnTo=%2Fpatterns%2Fsurfaces');
});

it('stays on a page that was opened without signing in', async () => {
  const { harness } = await openPatterns('/patterns/surfaces', 'signed_out');

  await harness.fixture.whenStable();

  expect(TestBed.inject(Router).url).toBe('/patterns/surfaces');
});
