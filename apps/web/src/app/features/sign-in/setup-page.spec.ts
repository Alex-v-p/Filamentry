import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import { sessionInterceptor } from '../../core/api/interceptors';
import { SessionInfo, SessionState, SessionStore } from '../../core/auth/session-store';
import { SetupPage } from './setup-page';

@Component({ template: '' })
class Empty {}

const CODE = 'MARKER-setup-code';

const PASSWORD = 'MARKER-password-é';

function sessionInfo(state: SessionState): SessionInfo {
  return {
    state,
    auth_enabled: true,
    insecure_cookie: false,
    insecure_transport: false,
    setup_reason: state === 'setup_required' ? 'first' : null,
    setup_code_kind: state === 'setup_required' ? 'log' : null,
  };
}

async function openSetup() {
  TestBed.configureTestingModule({
    providers: [
      provideHttpClient(withInterceptors([sessionInterceptor])),
      provideHttpClientTesting(),
      provideRouter([
        { path: '', component: Empty },
        { path: 'setup', component: SetupPage },
      ]),
    ],
  });

  const http = TestBed.inject(HttpTestingController);
  const harness = await RouterTestingHarness.create();

  await harness.navigateByUrl('/setup');

  const page = () => harness.routeNativeElement!;

  const answerSession = async (state: SessionState) => {
    await vi.waitFor(() => http.expectOne('/api/v1/auth/session').flush(sessionInfo(state)));
    await harness.fixture.whenStable();
  };

  // The guard of the real route reads the session; here the test does.
  void TestBed.inject(SessionStore).load();
  await answerSession('setup_required');

  const inputs = () => [...page().querySelectorAll('input')];

  const fill = async (code: string, password: string) => {
    [code, password, password].forEach((value, index) => {
      inputs()[index].value = value;
      inputs()[index].dispatchEvent(new Event('input'));
    });
    await harness.fixture.whenStable();
  };

  const finish = async () => {
    page().querySelector('form')!.dispatchEvent(new Event('submit'));
    await harness.fixture.whenStable();
  };

  return { http, harness, page, inputs, fill, finish, answerSession };
}

function everythingTheBrowserKeeps(): string {
  return JSON.stringify([{ ...sessionStorage }, { ...localStorage }, history.state, location.href]);
}

afterEach(() => {
  TestBed.resetTestingModule();
});

describe('setup page', () => {
  it('asks by the key after a lost answer and keeps nothing over a reload', async () => {
    const first = await openSetup();

    await first.fill(CODE, PASSWORD.normalize('NFD'));
    await first.finish();

    const sent = first.http.expectOne('/api/v1/auth/setup');
    const key = sent.request.headers.get('Idempotency-Key')!;

    expect(sent.request.body).toEqual({ setup_token: CODE, password: PASSWORD.normalize('NFC') });
    sent.error(new ProgressEvent('error'));

    await vi.waitFor(() =>
      first.http
        .expectOne(`/api/v1/auth/setup/${key}/outcome`)
        .flush({ state: 'working', problem: null }),
    );
    await first.harness.fixture.whenStable();

    // Locked: a second try may not go out with other values.
    await first.finish();
    first.http.expectNone('/api/v1/auth/setup');
    expect(everythingTheBrowserKeeps()).not.toContain('MARKER');

    TestBed.resetTestingModule();
    const second = await openSetup();

    expect(second.inputs().map((input) => input.value)).toEqual(['', '', '']);
    second.http.verify();
    expect(everythingTheBrowserKeeps()).not.toContain('MARKER');
  });

  it('says the password was saved when it worked without signing in here', async () => {
    const { http, fill, finish, answerSession, page } = await openSetup();

    await fill(CODE, PASSWORD);
    await finish();

    const sent = http.expectOne('/api/v1/auth/setup');
    const key = sent.request.headers.get('Idempotency-Key');

    sent.error(new ProgressEvent('error'));
    await vi.waitFor(() =>
      http.expectOne(`/api/v1/auth/setup/${key}/outcome`).flush({ state: 'done', problem: null }),
    );
    await answerSession('signed_out');

    expect(page().querySelector('form')).toBeNull();
    expect(page().querySelector('app-note')).not.toBeNull();
  });

  it('marks a refused code and sends a new key with the next try', async () => {
    const { http, fill, finish, inputs, harness } = await openSetup();
    const keys: (string | null)[] = [];

    await fill(CODE, PASSWORD);

    for (let attempt = 0; attempt < 2; attempt++) {
      await finish();

      const sent = http.expectOne('/api/v1/auth/setup');

      keys.push(sent.request.headers.get('Idempotency-Key'));
      sent.flush(
        { code: 'wrong_setup_code', detail: 'd', about_key: true },
        { status: 422, statusText: 'x' },
      );
      await vi.waitFor(() => expect(inputs()[0].getAttribute('aria-invalid')).toBe('true'));
    }

    await harness.fixture.whenStable();
    expect(inputs()[1].value).toBe(PASSWORD);
    expect(new Set(keys).size).toBe(2);
  });

  it('sends nothing while a field has a mistake', async () => {
    const { http, fill, finish } = await openSetup();

    await fill(CODE, 'short');
    await finish();

    http.expectNone('/api/v1/auth/setup');
  });
});
