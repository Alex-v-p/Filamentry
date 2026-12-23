import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Component, EnvironmentInjector, runInInjectionContext } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { of } from 'rxjs';

import { createEditForm } from '../../shared/ui/forms/form/edit-form';
import { sessionInterceptor } from '../api/interceptors';
import { redirectWhenSessionEnds } from './session-redirect';
import { SessionInfo, SessionState, SessionStore } from './session-store';
import { SIGN_IN_DIALOG_CODE, SignInAgain } from './sign-in-again';

@Component({ template: '' })
class Empty {}

/** The sign-out mark that all tabs of a browser share. */
const MARK = 'filamentry.last-sign-out';

function sessionInfo(state: SessionState): SessionInfo {
  return {
    state,
    auth_enabled: true,
    insecure_cookie: false,
    insecure_transport: false,
    csrf_token: state === 'signed_in' ? 'synthetic-token' : null,
  };
}

/** A signed-in tab with a real form in which a weight is typed and not saved. */
async function openForm(providers: unknown[] = []) {
  TestBed.configureTestingModule({
    providers: [
      provideHttpClient(withInterceptors([sessionInterceptor])),
      provideHttpClientTesting(),
      provideRouter([
        { path: 'sign-in', component: Empty },
        { path: 'setup', component: Empty },
      ]),
      ...(providers as []),
    ],
  });

  const http = TestBed.inject(HttpTestingController);
  const store = TestBed.inject(SessionStore);
  const sent = vi.fn(() => of({ values: { weight: '' }, version: 2, changedAt: null }));

  const loading = store.load();

  http.expectOne('/api/v1/auth/session').flush(sessionInfo('signed_in'));
  await loading;
  TestBed.runInInjectionContext(redirectWhenSessionEnds);

  const form = runInInjectionContext(TestBed.inject(EnvironmentInjector), () =>
    createEditForm<{ weight: string }, unknown>({
      id: 'synthetic-weight',
      record: { values: { weight: '359' }, version: 1 },
      fields: { weight: { label: 'Weight', noun: 'the weight' } },
      whenClosed: {
        name: () => 'The weight',
        about: 'Weight',
        saved: () => undefined,
        reopen: () => undefined,
      },
      send: sent,
      readStored: () => sent(),
    }),
  );

  TestBed.tick();
  form.fields.weight().value.set('356');

  const endSession = async () => {
    store.expired();
    http.expectOne('/api/v1/auth/session').flush(sessionInfo('signed_out'));
    await vi.waitFor(() => expect(store.state()).toBe('signed_out'));
    TestBed.tick();
  };

  const signIn = async () => {
    const signingIn = store.signIn('synthetic-password');

    http.expectOne('/api/v1/auth/sign-in').flush(sessionInfo('signed_in'));
    await signingIn;
    // Twice: the comparison of the sign-out mark runs first, then what the form makes of it.
    TestBed.tick();
    TestBed.tick();
  };

  return { http, form, sent, endSession, signIn };
}

afterEach(async () => {
  await TestBed.inject(SignInAgain).leave();
  TestBed.resetTestingModule();
  document.body.innerHTML = '';
  localStorage.clear();
  sessionStorage.clear();
});

describe('a form under "Sign in again"', () => {
  it('keeps what was typed when another tab signed out, and sends nothing', async () => {
    const { form, sent, endSession, signIn } = await openForm();

    localStorage.setItem(MARK, 'signed-out-in-another-tab');
    await endSession();
    await signIn();

    expect(form.values().weight).toBe('356');
    expect(form.changed()).toBe(true);
    expect(sent).not.toHaveBeenCalled();
  });

  it('is emptied by "Leave without saving", which signs no other tab out', async () => {
    const { form, endSession } = await openForm();

    localStorage.setItem(MARK, 'earlier');
    await endSession();
    await TestBed.inject(SignInAgain).leave();
    TestBed.tick();

    expect(form.values().weight).toBe('359');
    expect(localStorage.getItem(MARK)).toBe('earlier');
  });

  it('stays usable when the dialog cannot be loaded', async () => {
    const load = vi.fn(() => Promise.reject(new Error('synthetic: the file is gone')));
    const { form, endSession } = await openForm([{ provide: SIGN_IN_DIALOG_CODE, useValue: load }]);

    await endSession();

    await vi.waitFor(() => expect(document.body.textContent).toContain('Try again'));
    expect(load.mock.calls.length).toBeGreaterThan(1);
    expect(form.values().weight).toBe('356');
  });
});
