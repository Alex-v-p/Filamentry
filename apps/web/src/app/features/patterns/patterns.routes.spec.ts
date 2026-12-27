/** The pattern pages lie outside the shell, and a new one still starts at the top. */
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import { SessionInfo, SessionState, SessionStore } from '../../core/auth/session-store';
import { patternRoutes } from './patterns.routes';

@Component({ selector: 'app-empty', template: '' })
class Empty {}

afterEach(() => vi.restoreAllMocks());

function sessionInfo(state: SessionState): SessionInfo {
  return {
    state,
    auth_enabled: true,
    expires_at: null,
    demo_offered: false,
    insecure_cookie: false,
    insecure_transport: false,
    csrf_token: state === 'signed_in' ? 'synthetic-token' : null,
  };
}

/**
 * The real frame and session around empty pages, in a tab opened by its address: nothing has read
 * the session before the frame does.
 */
async function openPatterns(path: string, state: SessionState) {
  const [frame] = patternRoutes;
  const pages = ['lists', 'surfaces'].map((page) => ({ path: page, component: Empty }));

  TestBed.configureTestingModule({
    providers: [
      provideHttpClient(),
      provideHttpClientTesting(),
      provideRouter([
        { ...frame, path: 'patterns', children: pages },
        { path: 'sign-in', component: Empty },
      ]),
    ],
  });

  const harness = await RouterTestingHarness.create(path);
  const http = TestBed.inject(HttpTestingController);
  const session = TestBed.inject(SessionStore);
  const answer = async (read: () => Promise<void>, next: SessionState) => {
    http.expectOne('/api/v1/auth/session').flush(sessionInfo(next));
    await read();
    await harness.fixture.whenStable();
  };

  // The frame asked; this only waits for its read.
  await answer(() => session.ensureLoaded(), state);

  /** As after a message from the tab that signed out: the session is read again. */
  const signOutElsewhere = async () => {
    const loading = session.load();

    await answer(() => loading, 'signed_out');
  };

  return { harness, signOutElsewhere };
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
  const { harness, signOutElsewhere } = await openPatterns('/patterns/surfaces', 'signed_in');

  await signOutElsewhere();

  expect(TestBed.inject(Router).url).toBe('/sign-in?returnTo=%2Fpatterns%2Fsurfaces');
});

it('stays on a page that was opened without signing in', async () => {
  await openPatterns('/patterns/surfaces', 'signed_out');

  expect(TestBed.inject(Router).url).toBe('/patterns/surfaces');
});
