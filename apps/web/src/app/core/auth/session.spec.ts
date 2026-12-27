import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Component, EnvironmentInjector, Injector, createEnvironmentInjector } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';
import { firstValueFrom } from 'rxjs';

import { CsrfToken } from '../api/csrf-token';
import { sessionInterceptor } from '../api/interceptors';
import { SessionCache } from '../data/session-cache';
import { loadSession, requireSignedIn, requireSignedOut } from './guards';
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
    demo_offered: false,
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
        { path: 'setup', component: Empty, canActivate: [loadSession] },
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
    ['signed_out', '/setup', '/setup'],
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
  it.each([
    ['/api/v1/auth/sign-out', 'signOut'],
    ['/api/v1/auth/sign-out-everywhere', 'signOutEverywhere'],
  ] as const)('clears cached data and leaves for plain sign-in after %s', async (path, way) => {
    const { store, http, router } = await loadAs('signed_in');
    const clear = vi.fn();

    TestBed.inject(SessionCache).register(clear);
    TestBed.runInInjectionContext(redirectWhenSessionEnds);
    await router.navigateByUrl('/models/7');
    TestBed.tick();

    const signingOut = store[way]();

    http.expectOne(path).flush(sessionInfo('signed_out'));
    await signingOut;
    TestBed.tick();

    expect(clear).toHaveBeenCalledOnce();
    expect(TestBed.inject(CsrfToken).value).toBeNull();
    // Leaving was the owner's choice: the next sign-in starts at the library.
    await vi.waitFor(() => expect(router.url).toBe('/sign-in'));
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

    const changing = firstValueFrom(
      store.changePassword('synthetic-old', 'synthetic-new', 'synthetic-key'),
    );

    store.expired();
    http.expectNone('/api/v1/auth/session');

    const request = http.expectOne('/api/v1/auth/change-password');

    expect(request.request.headers.get('Idempotency-Key')).toBe('synthetic-key');
    request.flush(sessionInfo('signed_in'));
    await changing;

    expect(store.state()).toBe('signed_in');
    expect(clear).not.toHaveBeenCalled();
  });

  it('reads the session again once a cancelled setup is over', async () => {
    const { store, http } = await loadAs('setup_required');
    const setting = store
      .setup('synthetic-code', 'synthetic-password', 'empty', 'synthetic-key')
      .subscribe();

    setting.unsubscribe();
    expect(http.expectOne('/api/v1/auth/setup').cancelled).toBe(true);

    const loading = store.load();

    http.expectOne('/api/v1/auth/session').flush(sessionInfo('signed_out'));
    await loading;

    expect(store.state()).toBe('signed_out');
  });

  it('stays signed in when a 401 came from an earlier session', async () => {
    const { store, http } = await loadAs('signed_in');

    store.expired();
    store.expired();
    http.expectOne('/api/v1/auth/session').flush(sessionInfo('signed_in'));

    expect(store.state()).toBe('signed_in');
    expect(TestBed.inject(CsrfToken).value).toBe('synthetic-token');
  });

  it('asks again every 10 s while the server never answered', async () => {
    vi.useFakeTimers();

    const { store, http } = setup();
    const unreachable = () =>
      http.expectOne('/api/v1/auth/session').error(new ProgressEvent('error'));

    void store.load();
    unreachable();
    await vi.advanceTimersByTimeAsync(10_000);
    unreachable();
    await vi.advanceTimersByTimeAsync(9000);
    http.expectNone('/api/v1/auth/session');
    await vi.advanceTimersByTimeAsync(1000);
    http.expectOne('/api/v1/auth/session').flush(sessionInfo('signed_in'));
    await vi.advanceTimersByTimeAsync(60_000);

    expect(store.state()).toBe('signed_in');
    http.expectNone('/api/v1/auth/session');
    vi.useRealTimers();
  });

  it('keeps asking when a read of the session never gets an answer', async () => {
    vi.useFakeTimers();
    const { store, http } = setup();

    void store.load();
    const hanging = http.expectOne('/api/v1/auth/session');

    await vi.advanceTimersByTimeAsync(15_000);
    await vi.advanceTimersByTimeAsync(10_000);
    http.expectOne('/api/v1/auth/session').flush(sessionInfo('signed_out'));
    await vi.advanceTimersByTimeAsync(0);

    expect(hanging.cancelled).toBe(true);
    expect(store.state()).toBe('signed_out');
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
