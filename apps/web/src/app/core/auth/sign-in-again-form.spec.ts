import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Component, EnvironmentInjector, runInInjectionContext } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { of } from 'rxjs';

import { createEditForm } from '../../shared/ui/forms/form/edit-form';
import { sessionInterceptor } from '../api/interceptors';
import { PendingSaves } from '../saves/pending-saves';
import { redirectWhenSessionEnds } from './session-redirect';
import { SessionInfo, SessionState, SessionStore } from './session-store';
import { SignInAgain } from './sign-in-again';

@Component({ template: '' })
class Empty {}

/** The sign-out mark that all tabs of a browser share. */
const MARK = 'filamentry.last-sign-out';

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

/** A signed-in tab with a real form in which a weight is typed and not saved. */
async function openForm() {
  TestBed.configureTestingModule({
    providers: [
      provideHttpClient(withInterceptors([sessionInterceptor])),
      provideHttpClientTesting(),
      provideRouter([
        { path: 'sign-in', component: Empty },
        { path: 'setup', component: Empty },
      ]),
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

  it('is emptied by a later sign-out elsewhere that did not hold the page', async () => {
    const { form, endSession, signIn } = await openForm();

    await endSession();
    await signIn();

    // The tab slept while another one signed out and in again.
    localStorage.setItem(MARK, 'signed-out-while-asleep');
    document.dispatchEvent(new Event('visibilitychange'));
    TestBed.tick();
    TestBed.tick();

    expect(form.values().weight).toBe('359');
  });

  it('is emptied by a sign-out in this tab after it was kept once', async () => {
    const { form, endSession, signIn } = await openForm();

    localStorage.setItem(MARK, 'signed-out-in-another-tab');
    await endSession();
    await signIn();

    TestBed.inject(PendingSaves).discardAll();
    TestBed.tick();

    expect(form.values().weight).toBe('359');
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

  it('has the dialog at once, so it opens when no more files can be loaded', async () => {
    const { endSession } = await openForm();

    await endSession();

    // No waiting: code that had to be fetched first could not be there yet.
    expect(document.querySelector('app-sign-in-again')).not.toBeNull();
  });
});
