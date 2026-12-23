import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Component, EnvironmentInjector, Injector, createEnvironmentInjector } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';

import { CsrfToken } from '../api/csrf-token';
import { sessionInterceptor } from '../api/interceptors';
import { SessionCache } from '../data/session-cache';
import type { SessionInfo, SessionState } from './auth-api';
import { requireSetup, requireSignedIn, requireSignedOut } from './guards';
import { safeReturnUrl } from './return-url';
import { redirectWhenSessionEnds } from './session-redirect';
import { SessionStore } from './session-store';

@Component({ template: '' })
class Empty {}

function sessionInfo(state: SessionState): SessionInfo {
  return {
    state,
    auth_enabled: true,
    expires_at: null,
    csrf_token: state === 'signed_in' ? 'synthetic-token' : null,
  };
}

function setup() {
  TestBed.configureTestingModule({
    providers: [
      provideHttpClient(withInterceptors([sessionInterceptor])),
      provideHttpClientTesting(),
      provideRouter([
        { path: '', component: Empty, canActivate: [requireSignedIn] },
        { path: 'models/:id', component: Empty, canActivate: [requireSignedIn] },
        { path: 'sign-in', component: Empty, canActivate: [requireSignedOut] },
        { path: 'setup', component: Empty, canActivate: [requireSetup] },
      ]),
    ],
  });

  return {
    store: TestBed.inject(SessionStore),
    http: TestBed.inject(HttpTestingController),
    router: TestBed.inject(Router),
  };
}

async function loadAs(state: SessionState) {
  const context = setup();
  const loading = context.store.load();

  context.http.expectOne('/api/v1/auth/session').flush(sessionInfo(state));
  await loading;

  return context;
}

describe('safeReturnUrl', () => {
  it('accepts paths of this app', () => {
    expect(safeReturnUrl('/models/1?tab=files#a')).toBe('/models/1?tab=files#a');
  });

  it.each([
    'https://example.invalid/',
    '//example.invalid',
    '/\\example.invalid',
    '/\t/example.invalid',
    '/..//example.invalid',
    'javascript:alert(1)',
    '/sign-in?returnTo=%2F',
    undefined,
  ])('sends %s home', (value) => {
    expect(safeReturnUrl(value)).toBe('/');
  });
});

describe('guards', () => {
  it.each([
    ['signed_out', '/models/7', '/sign-in?returnTo=%2Fmodels%2F7'],
    ['signed_out', '/setup', '/sign-in'],
    ['setup_required', '/models/7', '/setup'],
    ['signed_in', '/sign-in?returnTo=%2Fmodels%2F7', '/models/7'],
    ['signed_in', '/sign-in?returnTo=https%3A%2F%2Fexample.invalid', '/'],
  ] as const)('when %s, opening %s ends at %s', async (state, asked, expected) => {
    const { router } = await loadAs(state);

    await router.navigateByUrl(asked);

    expect(router.url).toBe(expected);
  });

  it('opens the page when the server cannot be reached, so that it can say so', async () => {
    const { router, http, store } = setup();
    const navigation = router.navigateByUrl('/models/7');

    await vi.waitFor(() =>
      http.expectOne('/api/v1/auth/session').error(new ProgressEvent('error')),
    );
    await navigation;

    expect(router.url).toBe('/models/7');
    expect(store.loadError()?.kind).toBe('unreachable');
  });
});

describe('SessionStore', () => {
  it('clears cached data and leaves the page on sign-out', async () => {
    const { store, http, router } = await loadAs('signed_in');
    const clear = vi.fn();

    TestBed.inject(SessionCache).register(clear);
    TestBed.runInInjectionContext(redirectWhenSessionEnds);
    await router.navigateByUrl('/models/7');
    TestBed.tick();

    const signingOut = store.signOut();

    http.expectOne('/api/v1/auth/sign-out').flush(sessionInfo('signed_out'));
    await signingOut;
    TestBed.tick();

    expect(clear).toHaveBeenCalledOnce();
    expect(TestBed.inject(CsrfToken).value).toBeNull();
    await vi.waitFor(() => expect(router.url).toBe('/sign-in?returnTo=%2Fmodels%2F7'));
  });

  it('ignores an older answer that arrives after a newer state', async () => {
    const { store, http } = await loadAs('signed_in');
    const loading = store.load();
    const slow = http.expectOne('/api/v1/auth/session');

    store.expired();
    slow.flush(sessionInfo('signed_in'));
    await loading;

    expect(store.state()).toBe('signed_out');
  });

  it('keeps the old session and reports why when signing in fails', async () => {
    const { store, http } = await loadAs('signed_out');
    const signingIn = store.signIn('synthetic-password');

    http
      .expectOne('/api/v1/auth/sign-in')
      .flush({ code: 'wrong_password', detail: 'd' }, { status: 401, statusText: 'x' });

    await expect(signingIn).rejects.toMatchObject({ code: 'wrong_password' });
    expect(store.state()).toBe('signed_out');
  });

  it('asks the server again when another tab changed the session', async () => {
    const { store, http } = await loadAs('signed_in');
    const otherTab = createEnvironmentInjector(
      [SessionStore],
      TestBed.inject(EnvironmentInjector),
      'other tab',
    ) as Injector;
    const other = otherTab.get(SessionStore);
    const signingOut = other.signOut();

    http.expectOne('/api/v1/auth/sign-out').flush(sessionInfo('signed_out'));
    await signingOut;

    await vi.waitFor(() => http.expectOne('/api/v1/auth/session').flush(sessionInfo('signed_out')));
    await vi.waitFor(() => expect(store.state()).toBe('signed_out'));
  });
});
