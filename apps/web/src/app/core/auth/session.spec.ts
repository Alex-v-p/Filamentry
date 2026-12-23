import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Component, EnvironmentInjector, Injector, createEnvironmentInjector } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';

import { CsrfToken } from '../api/csrf-token';
import { sessionInterceptor } from '../api/interceptors';
import { SessionCache } from '../data/session-cache';
import { requireSetup, requireSignedIn, requireSignedOut } from './guards';
import { safeReturnUrl } from './return-url';
import { redirectWhenSessionEnds } from './session-redirect';
import { SessionInfo, SessionState, SessionStore } from './session-store';

@Component({ template: '' })
class Empty {}

function sessionInfo(state: SessionState): SessionInfo {
  return {
    state,
    auth_enabled: true,
    expires_at: null,
    insecure_cookie: false,
    insecure_transport: false,
    csrf_token: state === 'signed_in' ? 'synthetic-token' : null,
  };
}

/** A lazy page that opens only when the test says so. */
let openSlowPage: () => void;

function setup() {
  const slowPage = new Promise<typeof Empty>((resolve) => {
    openSlowPage = () => resolve(Empty);
  });

  TestBed.configureTestingModule({
    providers: [
      provideHttpClient(withInterceptors([sessionInterceptor])),
      provideHttpClientTesting(),
      provideRouter([
        { path: '', component: Empty, canActivate: [requireSignedIn] },
        { path: 'models/:id', component: Empty, canActivate: [requireSignedIn] },
        { path: 'slow', loadComponent: () => slowPage, canActivate: [requireSignedIn] },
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

    const signingOut = store.signOut();

    http.expectOne('/api/v1/auth/sign-out').flush(sessionInfo('signed_out'));
    await signingOut;
    slow.flush(sessionInfo('signed_in'));
    await loading;

    expect(store.state()).toBe('signed_out');
  });

  it('ignores a refused old request while the password is being changed', async () => {
    const { store, http } = await loadAs('signed_in');
    const clear = vi.fn();

    TestBed.inject(SessionCache).register(clear);

    const changing = store.changePassword('synthetic-old', 'synthetic-new');

    store.expired();
    http.expectNone('/api/v1/auth/session');
    http.expectOne('/api/v1/auth/change-password').flush(sessionInfo('signed_in'));
    await changing;

    expect(store.state()).toBe('signed_in');
    expect(clear).not.toHaveBeenCalled();
  });

  it('sends a new key with every try to set up or to change the password', async () => {
    const { store, http } = await loadAs('setup_required');
    const keys: (string | null)[] = [];

    const answer = (path: string) => {
      const request = http.expectOne(`/api/v1/auth/${path}`);

      keys.push(request.request.headers.get('Idempotency-Key'));
      request.flush(sessionInfo('signed_in'));
    };

    for (let attempt = 0; attempt < 2; attempt++) {
      const settingUp = store.setup('synthetic-code', 'synthetic-password');
      answer('setup');
      await settingUp;

      const changing = store.changePassword('synthetic-password', 'synthetic-new');
      answer('change-password');
      await changing;
    }

    expect(keys).not.toContain(null);
    expect(new Set(keys).size).toBe(4);
  });

  it('stays signed in when a 401 came from an earlier session', async () => {
    const { store, http } = await loadAs('signed_in');

    store.expired();
    store.expired();
    http.expectOne('/api/v1/auth/session').flush(sessionInfo('signed_in'));

    expect(store.state()).toBe('signed_in');
    expect(TestBed.inject(CsrfToken).value).toBe('synthetic-token');
  });

  it('retries the first read with a longer wait each time', async () => {
    vi.useFakeTimers();

    const { store, http } = setup();
    const unreachable = () =>
      http.expectOne('/api/v1/auth/session').error(new ProgressEvent('error'));

    void store.load();
    unreachable();
    await vi.advanceTimersByTimeAsync(1000);
    unreachable();
    await vi.advanceTimersByTimeAsync(1000);
    http.expectNone('/api/v1/auth/session');
    await vi.advanceTimersByTimeAsync(1000);
    http.expectOne('/api/v1/auth/session').flush(sessionInfo('signed_in'));
    await vi.advanceTimersByTimeAsync(60_000);

    expect(store.state()).toBe('signed_in');
    http.expectNone('/api/v1/auth/session');
    vi.useRealTimers();
  });

  it('leaves a page opened while unreachable once the server says signed out', async () => {
    const { store, http, router } = setup();

    TestBed.runInInjectionContext(redirectWhenSessionEnds);

    const navigation = router.navigateByUrl('/models/7');

    await vi.waitFor(() =>
      http.expectOne('/api/v1/auth/session').error(new ProgressEvent('error')),
    );
    await navigation;

    // The first data request of the page is refused.
    store.expired();
    http.expectOne('/api/v1/auth/session').flush(sessionInfo('signed_out'));

    await vi.waitFor(() => expect(router.url).toBe('/sign-in?returnTo=%2Fmodels%2F7'));
  });

  it('leaves a lazy page that opens after the server said signed out', async () => {
    const { store, http, router } = setup();

    TestBed.runInInjectionContext(redirectWhenSessionEnds);

    const navigation = router.navigateByUrl('/slow');

    await vi.waitFor(() =>
      http.expectOne('/api/v1/auth/session').error(new ProgressEvent('error')),
    );

    const retry = store.load();

    http.expectOne('/api/v1/auth/session').flush(sessionInfo('signed_out'));
    await retry;
    TestBed.tick();
    openSlowPage();
    await navigation;

    await vi.waitFor(() => expect(router.url).toBe('/sign-in?returnTo=%2Fslow'));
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
