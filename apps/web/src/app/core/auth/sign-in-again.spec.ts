import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';

import { UnsavedChanges } from '../../shared/ui/surface/leave-page';
import { sessionInterceptor } from '../api/interceptors';
import { SessionCache } from '../data/session-cache';
import { loadSession, requireSignedIn, requireSignedOut, stayWhileSigningIn } from './guards';
import { redirectWhenSessionEnds } from './session-redirect';
import { SessionInfo, SessionState, SessionStore } from './session-store';
import { SignInAgain } from './sign-in-again';

@Component({ template: '' })
class Empty {}

function sessionInfo(state: SessionState): SessionInfo {
  return {
    state,
    auth_enabled: true,
    demo_offered: false,
    insecure_cookie: false,
    insecure_transport: false,
    csrf_token: state === 'signed_in' ? 'synthetic-token' : null,
  };
}

const dialog = () => document.querySelector<HTMLElement>('app-sign-in-again');

/** A signed-in page with, when `typed`, a weight that isn't saved. */
async function openPage(typed: string | null) {
  TestBed.configureTestingModule({
    providers: [
      provideHttpClient(withInterceptors([sessionInterceptor])),
      provideHttpClientTesting(),
      provideRouter([
        {
          path: 'spools',
          component: Empty,
          canActivate: [requireSignedIn],
          canDeactivate: [stayWhileSigningIn],
        },
        { path: 'sign-in', component: Empty, canActivate: [requireSignedOut] },
        { path: 'setup', component: Empty, canActivate: [loadSession] },
      ]),
    ],
  });

  const http = TestBed.inject(HttpTestingController);
  const router = TestBed.inject(Router);
  const store = TestBed.inject(SessionStore);
  const clear = vi.fn();
  const discard = vi.fn(() => (typed = null));

  TestBed.inject(SessionCache).register(clear);
  TestBed.runInInjectionContext(redirectWhenSessionEnds);

  const loading = store.load();

  http.expectOne('/api/v1/auth/session').flush(sessionInfo('signed_in'));
  await loading;
  await router.navigateByUrl('/spools');

  TestBed.inject(UnsavedChanges).register({
    sentence: () => typed,
    lastField: () => null,
    discard,
  });

  const endSession = async () => {
    store.expired();
    http.expectOne('/api/v1/auth/session').flush(sessionInfo('signed_out'));
    await vi.waitFor(() => expect(store.state()).toBe('signed_out'));
    TestBed.tick();
  };

  return { http, router, store, clear, discard, endSession };
}

function submitPassword(password: string): void {
  const input = dialog()!.querySelector('input')!;

  input.value = password;
  input.dispatchEvent(new Event('input'));
  dialog()!.querySelector('form')!.dispatchEvent(new Event('submit'));
}

afterEach(() => {
  TestBed.inject(SignInAgain).leave();
  TestBed.resetTestingModule();
  document.body.innerHTML = '';
});

describe('Sign in again', () => {
  it('keeps the page and what was typed until the owner signed in, and saves nothing', async () => {
    const { http, router, store, clear, endSession } = await openPage(
      'You changed the weight of Black E.',
    );

    await endSession();

    await vi.waitFor(() => expect(dialog()).not.toBeNull());
    expect(clear).not.toHaveBeenCalled();
    await router.navigateByUrl('/sign-in');
    expect(router.url).toBe('/spools');

    submitPassword('synthetic-password');
    http.expectOne('/api/v1/auth/sign-in').flush(sessionInfo('signed_in'));
    await vi.waitFor(() => expect(store.state()).toBe('signed_in'));
    TestBed.tick();

    await vi.waitFor(() => expect(dialog()).toBeNull());
    expect(router.url).toBe('/spools');
    expect(clear).not.toHaveBeenCalled();
    // Nothing else went out: the owner presses Save again.
    http.verify();
  });

  it('drops everything and shows the sign-in page on "Leave without saving"', async () => {
    const { router, clear, discard, endSession } = await openPage('You changed the name of A.');

    await endSession();
    await TestBed.inject(SignInAgain).leave();

    expect(discard).toHaveBeenCalled();
    expect(clear).toHaveBeenCalledOnce();
    expect(router.url).toBe('/sign-in');
    await vi.waitFor(() => expect(dialog()).toBeNull());
  });

  it('goes to the sign-in page when nothing was typed', async () => {
    const { router, clear, endSession } = await openPage(null);

    await endSession();

    await vi.waitFor(() => expect(router.url).toBe('/sign-in?returnTo=%2Fspools'));
    expect(clear).toHaveBeenCalledOnce();
    expect(dialog()).toBeNull();
  });

  it('counts a sign-out whose answer got lost as the owner’s, and drops what was typed', async () => {
    const { http, router, store, discard } = await openPage('You changed the name of A.');

    const signingOut = store.signOut().catch(() => 'lost');

    http.expectOne('/api/v1/auth/sign-out').error(new ProgressEvent('error'));
    await signingOut;
    http.expectOne('/api/v1/auth/session').flush(sessionInfo('signed_out'));

    await vi.waitFor(() => expect(router.url).toBe('/sign-in'));
    expect(store.endedHow()).toBe('signed_out');
    expect(discard).toHaveBeenCalled();
    expect(dialog()).toBeNull();
  });

  it('keeps what was typed after a sign-out that got no answer, and asks to sign in', async () => {
    const { http, store, discard } = await openPage('You changed the name of A.');

    const signingOut = store.signOut().catch(() => 'lost');

    http.expectOne('/api/v1/auth/sign-out').error(new ProgressEvent('error'));
    await signingOut;
    document.body.dispatchEvent(new Event('input', { bubbles: true }));
    http.expectOne('/api/v1/auth/session').flush(sessionInfo('signed_out'));
    await vi.waitFor(() => expect(store.state()).toBe('signed_out'));
    TestBed.tick();

    await vi.waitFor(() => expect(dialog()).not.toBeNull());
    expect(discard).not.toHaveBeenCalled();
  });

  it('keeps what was typed when a sign-out without an answer had not worked', async () => {
    const { http, store, discard, endSession } = await openPage('You changed the name of A.');

    const signingOut = store.signOut().catch(() => 'lost');

    http.expectOne('/api/v1/auth/sign-out').error(new ProgressEvent('error'));
    await signingOut;
    http.expectOne('/api/v1/auth/session').flush(sessionInfo('signed_in'));
    await new Promise((resolve) => setTimeout(resolve));
    // Much later, the session ends for another reason.
    await endSession();

    await vi.waitFor(() => expect(dialog()).not.toBeNull());
    expect(discard).not.toHaveBeenCalled();
  });

  it('opens while a password change has no result, and keeps nothing about it', async () => {
    const { endSession } = await openPage(null);

    TestBed.inject(SignInAgain).expectPasswordChange();
    await endSession();

    await vi.waitFor(() => expect(dialog()).not.toBeNull());
    expect(JSON.stringify([{ ...sessionStorage }, { ...localStorage }, history.state])).not.toMatch(
      /password/i,
    );
  });

  it('keeps the password and unlocks the field when signing in gets no answer', async () => {
    const { http, endSession } = await openPage('You changed the name of A.');

    await endSession();
    await vi.waitFor(() => expect(dialog()).not.toBeNull());
    submitPassword('synthetic-password');
    http.expectOne('/api/v1/auth/sign-in').error(new ProgressEvent('error'));
    TestBed.tick();

    const input = dialog()!.querySelector('input')!;

    await vi.waitFor(() => expect(dialog()!.querySelector('app-note')).not.toBeNull());
    expect(input.value).toBe('synthetic-password');
    expect(input.readOnly).toBe(false);
    expect(input.getAttribute('aria-invalid')).toBeNull();
  });

  it('goes to setup when the password was reset on the server', async () => {
    const { http, router, store, endSession } = await openPage('You changed the name of A.');

    await endSession();
    await vi.waitFor(() => expect(dialog()).not.toBeNull());

    const reading = store.load();

    http.expectOne('/api/v1/auth/session').flush(sessionInfo('setup_required'));
    await reading;
    submitPassword('synthetic-password');

    await vi.waitFor(() => expect(router.url).toBe('/setup'));
    http.expectNone('/api/v1/auth/sign-in');
  });

  it('goes to setup on the first press when the reset is only found out by signing in', async () => {
    const { http, router, endSession } = await openPage('You changed the name of A.');

    await endSession();
    await vi.waitFor(() => expect(dialog()).not.toBeNull());
    submitPassword('synthetic-password');

    http
      .expectOne('/api/v1/auth/sign-in')
      .flush(
        { code: 'setup_required', detail: 'Choose a password first.' },
        { status: 409, statusText: 'x' },
      );
    const read = await vi.waitFor(() => http.expectOne('/api/v1/auth/session'));

    // The answer takes a while, as over a network.
    await new Promise((resolve) => setTimeout(resolve));
    read.flush(sessionInfo('setup_required'));

    await vi.waitFor(() => expect(router.url).toBe('/setup'));
  });
});
