import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ApplicationRef, Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { sessionInterceptor } from '../../../core/api/interceptors';
import { SessionStore } from '../../../core/auth/session-store';
import { SignInAgain } from '../../../core/auth/sign-in-again';
import { PendingSaves } from '../../../core/saves/pending-saves';
import { forgetKeptSaves, problemBody } from '../../../core/saves/save-testing';
import { FORM_SURFACES } from '../../../shared/ui/forms/pickers/form-surfaces';
import { Surfaces } from '../../../shared/ui/surface';
import { UnsavedToast } from '../../../shared/ui/toast/unsaved-toast';
import { button, press, pressEscape } from '../testing';
import { changedText, openPasswordDialog } from './password-dialog';
import { momentWords } from './when-words';

const CURRENT = 'MARKER-password-now';

const NEXT = 'MARKER-password-next';

@Component({ template: '' })
class Empty {}

async function openDialog() {
  TestBed.configureTestingModule({
    providers: [
      provideHttpClient(withInterceptors([sessionInterceptor])),
      provideHttpClientTesting(),
      { provide: FORM_SURFACES, useExisting: Surfaces },
      provideRouter([{ path: '**', component: Empty }]),
    ],
  });

  const http = TestBed.inject(HttpTestingController);
  const app = TestBed.inject(ApplicationRef);
  const loaded = TestBed.inject(SessionStore).load();

  http.expectOne('/api/v1/auth/session').flush({
    state: 'signed_in',
    auth_enabled: true,
    demo_offered: false,
    insecure_cookie: false,
    insecure_transport: false,
  });
  await loaded;

  TestBed.inject(UnsavedToast);
  openPasswordDialog(TestBed.inject(Surfaces));
  await app.whenStable();

  const inputs = () => [
    ...document.querySelectorAll<HTMLInputElement>('app-password-dialog input'),
  ];

  const send = async () => {
    [CURRENT, NEXT, NEXT].forEach((value, index) => {
      inputs()[index].value = value;
      inputs()[index].dispatchEvent(new Event('input'));
    });
    await app.whenStable();
    document.querySelector('app-password-dialog form')!.dispatchEvent(new Event('submit'));
    await app.whenStable();
  };

  /** Sends a change that gets no answer. Returns how its look-up is answered. */
  const loseAnswer = async () => {
    await send();

    const sent = http.expectOne('/api/v1/auth/change-password');
    const key = sent.request.headers.get('Idempotency-Key');

    sent.error(new ProgressEvent('error'));

    const lookUp = await vi.waitFor(() => http.expectOne(`/api/v1/system/saves/${key}/outcome`));

    await app.whenStable();

    return lookUp;
  };

  return { http, app, inputs, send, loseAnswer };
}

function everythingTheBrowserKeeps(): string {
  return JSON.stringify([{ ...sessionStorage }, { ...localStorage }, history.state, location.href]);
}

afterEach(() => {
  TestBed.resetTestingModule();
  forgetKeptSaves();
  document.querySelectorAll('.cdk-overlay-container').forEach((element) => element.remove());
});

const REFUSED = {
  state: 'refused',
  result: null,
  problem: problemBody('wrong_password', 401, 'That password is not right.'),
};

describe('changing the password', () => {
  it('shows both missing passwords on the first press and sends no request', async () => {
    const { app, http, inputs } = await openDialog();

    document.querySelector<HTMLButtonElement>('app-password-dialog button[type="submit"]')!.click();
    await app.whenStable();

    const summary = document.querySelector('app-password-dialog app-submit-summary')!;
    expect(summary.textContent).toContain('Type your password first.');
    expect(summary.textContent).toContain('at least 10 characters');
    expect(document.activeElement).toBe(inputs()[0]);
    http.expectNone('/api/v1/auth/change-password');
  });
  it('uses the supplied clock for the sign-in date', () => {
    const now = Date.parse('2026-03-29T22:30:00Z');

    expect(momentWords('2026-03-29T21:45:00Z', now, ', ')).toBe('yesterday, 23:45');
    expect(momentWords('2026-03-29T22:45:00Z', now, ', ')).toBe('today, 00:45');
    expect(momentWords('2026-03-25T18:00:00Z', now, ', ')).toBe('Wed 25 Mar, 19:00');
  });

  it('empties the fields and keeps the reason when the look-up says it was refused', async () => {
    const { app, inputs, loseAnswer } = await openDialog();
    const lookUp = await loseAnswer();

    expect(TestBed.inject(SignInAgain).mayHaveChangedPassword()).toBe(true);
    lookUp.flush(REFUSED);
    await vi.waitFor(() => expect(inputs().map((input) => input.value)).toEqual(['', '', '']));
    await app.whenStable();

    expect(inputs().map((input) => input.getAttribute('aria-invalid'))).toEqual([
      'true',
      null,
      null,
    ]);
    expect(TestBed.inject(SignInAgain).mayHaveChangedPassword()).toBe(false);

    await press(button('Cancel'));
    expect(inputs()).toHaveLength(0);
  });

  it('keeps what was typed when the server refuses it at once', async () => {
    const { http, app, inputs, send } = await openDialog();

    await send();
    http
      .expectOne('/api/v1/auth/change-password')
      .flush(REFUSED.problem, { status: 401, statusText: 'Unauthorized' });
    await vi.waitFor(() => expect(inputs()[0].getAttribute('aria-invalid')).toBe('true'));
    await app.whenStable();

    expect(inputs().map((input) => input.value)).toEqual([CURRENT, NEXT, NEXT]);
    expect(TestBed.inject(SignInAgain).mayHaveChangedPassword()).toBe(false);
  });

  it('still says to try both passwords when it was closed before the session ended', async () => {
    const { http, app, inputs, loseAnswer } = await openDialog();
    const lookUp = await loseAnswer();

    await press(button('Close'));
    expect(inputs()).toHaveLength(0);
    expect(TestBed.inject(SignInAgain).mayHaveChangedPassword()).toBe(true);

    lookUp.flush(problemBody('not_signed_in', 401, 'Sign in.'), {
      status: 401,
      statusText: 'Unauthorized',
    });
    await vi.waitFor(() =>
      http.expectOne('/api/v1/auth/session').flush({
        state: 'signed_out',
        auth_enabled: true,
        demo_offered: false,
        insecure_cookie: false,
        insecure_transport: false,
      }),
    );
    await app.whenStable();

    await vi.waitFor(() =>
      expect(document.body.textContent).toContain('Try the new one first, then the old one.'),
    );
  });

  it('expects nothing any more once a closed change is refused, and opens again', async () => {
    const { app, inputs, loseAnswer } = await openDialog();
    const lookUp = await loseAnswer();

    await press(button('Close'));
    lookUp.flush(REFUSED);
    await vi.waitFor(() => expect(TestBed.inject(PendingSaves).unsaved()).toHaveLength(1));
    await app.whenStable();
    expect(TestBed.inject(SignInAgain).mayHaveChangedPassword()).toBe(false);

    TestBed.inject(PendingSaves).unsaved()[0].reopen();
    await vi.waitFor(() => expect(inputs()).toHaveLength(3));
    await app.whenStable();
    expect(inputs().map((input) => input.value)).toEqual(['', '', '']);
    expect(inputs()[0].getAttribute('aria-invalid')).toBe('true');
  });

  it('closes at once with Escape when it is empty, and asks after one character', async () => {
    const { app, inputs } = await openDialog();
    const type = async (text: string) => {
      inputs()[0].value = text;
      inputs()[0].dispatchEvent(new Event('input'));
      await app.whenStable();
    };

    await type('x');
    await pressEscape();
    expect(button('Keep editing')).toBeTruthy();

    await press(button('Keep editing'));
    await type('');
    await pressEscape();
    expect(inputs()).toHaveLength(0);
  });

  it('keeps no typed password in the browser, also after a lost answer and a reload', async () => {
    const first = await openDialog();

    await first.send();
    first.http.expectOne('/api/v1/auth/change-password').error(new ProgressEvent('error'));
    await first.app.whenStable();
    expect(everythingTheBrowserKeeps()).not.toContain('MARKER');

    TestBed.resetTestingModule();
    document.querySelectorAll('.cdk-overlay-container').forEach((element) => element.remove());
    const second = await openDialog();

    expect(second.inputs().map((input) => input.value)).toEqual(['', '', '']);
    expect(everythingTheBrowserKeeps()).not.toContain('MARKER');
  });

  it('empties the fields when the look-up says that the change never arrived', async () => {
    const { http, app, inputs, send } = await openDialog();

    await send();

    const sent = http.expectOne('/api/v1/auth/change-password');
    const key = sent.request.headers.get('Idempotency-Key');

    sent.error(new ProgressEvent('error'));
    await vi.waitFor(() =>
      http
        .expectOne(`/api/v1/system/saves/${key}/outcome`)
        .flush({ state: 'closed', result: null, problem: null }),
    );

    await vi.waitFor(() => expect(inputs().map((input) => input.value)).toEqual(['', '', '']));
  });

  it('counts the other devices that were signed out', () => {
    expect(changedText(0)).toBe('Password changed.');
    expect(changedText(1)).toContain('other device was');
    expect(changedText(3)).toContain('3 other devices');
  });
});
