import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ApplicationRef } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { sessionInterceptor } from '../../../core/api/interceptors';
import { SessionStore } from '../../../core/auth/session-store';
import { forgetKeptSaves } from '../../../core/saves/save-testing';
import { FORM_SURFACES } from '../../../shared/ui/forms/pickers/form-surfaces';
import { Surfaces } from '../../../shared/ui/surface';
import { PasswordDialog, changedText } from './password-dialog';

const CURRENT = 'MARKER-password-now';

const NEXT = 'MARKER-password-next';

async function openDialog() {
  TestBed.configureTestingModule({
    providers: [
      provideHttpClient(withInterceptors([sessionInterceptor])),
      provideHttpClientTesting(),
      { provide: FORM_SURFACES, useExisting: Surfaces },
      provideRouter([]),
    ],
  });

  const http = TestBed.inject(HttpTestingController);
  const app = TestBed.inject(ApplicationRef);
  const loaded = TestBed.inject(SessionStore).load();

  http.expectOne('/api/v1/auth/session').flush({
    state: 'signed_in',
    auth_enabled: true,
    insecure_cookie: false,
    insecure_transport: false,
  });
  await loaded;

  TestBed.inject(Surfaces).open(PasswordDialog, { kind: 'dialog', title: 'Change your password' });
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

  return { http, app, inputs, send };
}

function everythingTheBrowserKeeps(): string {
  return JSON.stringify([{ ...sessionStorage }, { ...localStorage }, history.state, location.href]);
}

afterEach(() => {
  TestBed.resetTestingModule();
  forgetKeptSaves();
  document.querySelectorAll('.cdk-overlay-container').forEach((element) => element.remove());
});

describe('changing the password', () => {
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
