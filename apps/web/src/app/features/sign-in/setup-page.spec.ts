import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import { sessionInterceptor } from '../../core/api/interceptors';
import { loadSession, requireSignedOut } from '../../core/auth/guards';
import { SessionInfo, SessionState, SessionStore } from '../../core/auth/session-store';
import { NavigationMemory } from '../../core/shell/navigation-memory';
import { Toasts } from '../../shared/ui/toast';
import { SetupPage } from './setup-page';

@Component({ template: '' })
class Empty {}

const CODE = 'MARKER-setup-code';

const PASSWORD = 'MARKER-password-é';

function sessionInfo(state: SessionState): SessionInfo {
  return {
    state,
    auth_enabled: true,
    demo_offered: false,
    insecure_cookie: false,
    insecure_transport: false,
    setup_reason: state === 'setup_required' ? 'first' : null,
    setup_code_kind: state === 'setup_required' ? 'log' : null,
  };
}

async function openSetup(
  state: SessionState = 'setup_required',
  overrides = {},
  beforeOpening: (harness: RouterTestingHarness) => Promise<void> = async () => {},
) {
  TestBed.configureTestingModule({
    providers: [
      provideHttpClient(withInterceptors([sessionInterceptor])),
      provideHttpClientTesting(),
      provideRouter([
        { path: '', component: Empty },
        { path: 'setup', component: SetupPage, canActivate: [loadSession] },
        { path: 'sign-in', component: Empty, canActivate: [requireSignedOut] },
      ]),
    ],
  });

  const http = TestBed.inject(HttpTestingController);
  const harness = await RouterTestingHarness.create();

  const answerSession = async (answered: SessionState, changes = {}) => {
    await vi.waitFor(() =>
      http.expectOne('/api/v1/auth/session').flush({ ...sessionInfo(answered), ...changes }),
    );
    await harness.fixture.whenStable();
  };

  await beforeOpening(harness);

  const opening = harness.navigateByUrl('/setup');

  // The guard of the route reads the session.
  await answerSession(state, overrides);
  await opening;

  const page = () => harness.routeNativeElement!;

  const inputs = () => [...page().querySelectorAll('input')];

  const fill = async (code: string, password: string) => {
    [code, password, password].slice(0, inputs().length).forEach((value, index) => {
      inputs()[index].value = value;
      inputs()[index].dispatchEvent(new Event('input'));
    });
    await harness.fixture.whenStable();
  };

  const finish = async () => {
    page().querySelector('form')!.dispatchEvent(new Event('submit'));
    await harness.fixture.whenStable();
  };

  /** The first try, refused with this answer. */
  const refuse = async (code: string, status: number, context = {}) => {
    await fill(CODE, PASSWORD);
    await finish();
    http
      .expectOne('/api/v1/auth/setup')
      .flush({ code, detail: 'd', context, about_key: true }, { status, statusText: 'x' });
    await harness.fixture.whenStable();
  };

  const press = async (selector: string) => {
    page().querySelector<HTMLButtonElement>(selector)!.click();
    await harness.fixture.whenStable();
  };

  return { http, harness, page, inputs, fill, finish, answerSession, refuse, press };
}

const DEMO_NOT_LOADED = {
  state: 'none',
  models_done: 0,
  models_total: 13,
  spools_total: 7,
  differences: [],
  printer: 'none',
};

function everythingTheBrowserKeeps(): string {
  return JSON.stringify([{ ...sessionStorage }, { ...localStorage }, history.state, location.href]);
}

afterEach(() => {
  TestBed.resetTestingModule();
});

describe('setup page', () => {
  it('does not carry an invalid sample attempt into keyboard setup', async () => {
    const { http, fill, press, page } = await openSetup('setup_required', { demo_offered: true });
    await press('[data-sample-setup]');
    await fill(CODE, PASSWORD);
    page()
      .querySelector('input[type=password]')!
      .dispatchEvent(
        new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }),
      );
    await vi.waitFor(() =>
      expect(http.expectOne('/api/v1/auth/setup').request.body.start_with).toBe('empty'),
    );
  });
  it('asks by the key after a lost answer and keeps nothing over a reload', async () => {
    const first = await openSetup();

    await first.fill(CODE, PASSWORD.normalize('NFD'));
    await first.finish();

    const sent = first.http.expectOne('/api/v1/auth/setup');
    const key = sent.request.headers.get('Idempotency-Key')!;

    expect(sent.request.body).toEqual({
      setup_token: CODE,
      password: PASSWORD.normalize('NFC'),
      start_with: 'empty',
    });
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

    expect(second.inputs().map((input) => input.value)).toEqual(['', '']);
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
    // The form and the focus in it are gone, so the title that replaces them takes the focus.
    await vi.waitFor(() => expect(document.activeElement).toBe(page().querySelector('h1')));
    expect(document.activeElement).not.toBeNull();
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

  it('keeps the focus, without a mistake, when the owner comes from another page', async () => {
    vi.spyOn(window, 'scrollTo').mockImplementation(() => undefined);
    // As after a reset: the app is already running, and remembers where the focus goes.
    const { inputs, harness } = await openSetup('setup_required', {}, async (running) => {
      await running.navigateByUrl('/');
      TestBed.inject(NavigationMemory).start();
    });

    // The title would get the focus a moment after the navigation.
    await new Promise((resolve) => setTimeout(resolve, 20));
    await harness.fixture.whenStable();

    expect(document.activeElement).toBe(inputs()[0]);
    expect(inputs()[0].getAttribute('aria-invalid')).toBeNull();
  });

  it('leaves the typed code alone: no spell check, correction or capitals', async () => {
    const { inputs } = await openSetup();
    const code = inputs()[0];

    expect(code.getAttribute('spellcheck')).toBe('false');
    expect(code.getAttribute('autocorrect')).toBe('off');
    expect(code.getAttribute('autocapitalize')).toBe('off');
  });

  it('sends nothing while a field has a mistake', async () => {
    const { http, fill, finish } = await openSetup();

    await fill(CODE, 'short');
    await finish();

    http.expectNone('/api/v1/auth/setup');
  });

  it('starts empty with two entries and one tap even when sample data is available', async () => {
    const { http, inputs, fill, press } = await openSetup('setup_required', { demo_offered: true });

    expect(inputs()).toHaveLength(2);
    await fill(CODE, PASSWORD);
    await press('button[type="submit"]');

    const saved = http.expectOne('/api/v1/auth/setup');
    expect(saved.request.body.start_with).toBe('empty');
    saved.flush(sessionInfo('signed_in'));
    await vi.waitFor(() => expect(TestBed.inject(Router).url).toBe('/'));
    http.expectNone('/api/v1/demo');
  });

  it('explains both missing fields on Enter and focuses the setup code', async () => {
    const { http, inputs, page, harness } = await openSetup();

    inputs()[1].focus();
    inputs()[1].dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
    await harness.fixture.whenStable();

    const summary = page().querySelector('app-submit-summary')!;
    expect(summary.textContent).toContain('Fill in the setup code.');
    expect(summary.textContent).toContain('10 characters');
    expect(inputs().map((input) => input.getAttribute('aria-invalid'))).toEqual(['true', 'true']);
    expect(document.activeElement).toBe(inputs()[0]);
    http.expectNone('/api/v1/auth/setup');
  });

  it('starts with demo data when that is chosen, and shows how far it is', async () => {
    const { http, fill, press, page } = await openSetup('setup_required', { demo_offered: true });

    await fill(CODE, PASSWORD);
    await press('button[data-sample-setup]');

    const sent = http.expectOne('/api/v1/auth/setup');

    expect(sent.request.body).toMatchObject({ start_with: 'demo' });
    sent.flush(sessionInfo('signed_in'));

    const following = await vi.waitFor(() => http.expectOne('/api/v1/demo'));

    following.flush({
      state: 'loading',
      models_done: 6,
      models_total: 13,
      spools_total: 7,
      problem: null,
      differences: [],
      printer: 'none',
    });
    await vi.waitFor(() => expect(page().textContent).toContain('Adding demo models, 6 of 13'));

    const last = await vi.waitFor(() => http.expectOne('/api/v1/demo'), { timeout: 4000 });

    last.flush({ ...DEMO_NOT_LOADED, problem: 'The disk is full.' });
    await vi.waitFor(() => expect(page().textContent).toContain('The disk is full.'));
    expect(page().textContent).toContain('Start empty');
  });

  it('keeps password confirmation and offers no sample data after a reset', async () => {
    const { http, page, inputs, fill, finish } = await openSetup('setup_required', {
      setup_reason: 'reset',
      demo_offered: true,
    });

    expect(page().querySelector('button[data-sample-setup]')).toBeNull();
    expect(inputs()).toHaveLength(3);
    await fill(CODE, PASSWORD);
    inputs()[2].value = 'a different password';
    inputs()[2].dispatchEvent(new Event('input'));
    await finish();

    expect(page().querySelector('app-submit-summary')?.textContent).toContain('different');
    http.expectNone('/api/v1/auth/setup');
  });

  it('offers a first setup to restore a backup instead', async () => {
    const { page } = await openSetup();
    const link = [...page().querySelectorAll('a')].find(
      (found) => found.textContent!.trim() === 'Restore your backup',
    );

    expect(link?.getAttribute('href')).toBe('/guide#new-server');
  });

  it('leads to the sign-in page after the server refused as already set up', async () => {
    const { refuse, press, answerSession, page } = await openSetup();

    await refuse('already_set_up', 409);
    await answerSession('signed_out');
    expect(page().querySelector('form')).toBeNull();

    await press('button.pri');
    await answerSession('signed_out');

    await vi.waitFor(() => expect(TestBed.inject(Router).url).toBe('/sign-in'));
  });

  it('offers no fields when a password is set already', async () => {
    const { page } = await openSetup('signed_out');

    expect(page().querySelector('input')).toBeNull();
    expect(page().querySelector('button.pri')).not.toBeNull();
  });

  it('offers no fields over http', async () => {
    const { page } = await openSetup('setup_required', { insecure_transport: true });

    expect(page().querySelector('input')).toBeNull();
  });

  it('confirms a new password after a reset, which a first setup does not', async () => {
    const { http, fill, finish } = await openSetup('setup_required', {
      setup_reason: 'reset',
      setup_code_kind: 'reset',
    });
    const toast = vi.spyOn(TestBed.inject(Toasts), 'success');

    await fill(CODE, PASSWORD);
    await finish();
    http.expectOne('/api/v1/auth/setup').flush(sessionInfo('signed_in'));

    await vi.waitFor(() => expect(TestBed.inject(Router).url).toBe('/'));
    expect(toast).toHaveBeenCalledOnce();
  });

  it('counts a wait in seconds on the note and the button', async () => {
    const { refuse, page } = await openSetup();

    await refuse('too_many_attempts', 429, { retry_after_s: 1 });

    await vi.waitFor(() =>
      expect(page().querySelector('app-note')?.textContent).toContain('Wait 1 second'),
    );
    expect(page().querySelector('button[type="submit"]')!.textContent).toContain(
      'Finish setup in 1 s',
    );
  });

  it('sends nothing during a wait and keeps what was typed', async () => {
    const { http, refuse, finish, inputs } = await openSetup();

    await refuse('too_many_attempts', 429, { retry_after_s: 30 });
    await finish();

    http.expectNone('/api/v1/auth/setup');
    expect(inputs()[1].value).toBe(PASSWORD);
  });

  it('can be sent again when the server never saw the try', async () => {
    const { http, fill, finish, page } = await openSetup();

    await fill(CODE, PASSWORD);
    await finish();

    const sent = http.expectOne('/api/v1/auth/setup');
    const key = sent.request.headers.get('Idempotency-Key');

    sent.error(new ProgressEvent('error'));
    await vi.waitFor(() =>
      http.expectOne(`/api/v1/auth/setup/${key}/outcome`).flush({ state: 'closed', problem: null }),
    );
    // The result is in once the form offers to send again.
    await vi.waitFor(() => expect(page().querySelector('button[type="submit"]')).not.toBeNull());
    await finish();

    const again = http.expectOne('/api/v1/auth/setup');

    expect(again.request.headers.get('Idempotency-Key')).not.toBe(key);
  });

  it('retries the sample setup choice after the server never received it', async () => {
    const { http, fill, press, page } = await openSetup('setup_required', { demo_offered: true });
    await fill(CODE, PASSWORD);
    await press('[data-sample-setup]');

    const first = http.expectOne('/api/v1/auth/setup');
    const key = first.request.headers.get('Idempotency-Key');
    expect(first.request.body.start_with).toBe('demo');
    first.error(new ProgressEvent('error'));
    await vi.waitFor(() =>
      http.expectOne(`/api/v1/auth/setup/${key}/outcome`).flush({ state: 'closed', problem: null }),
    );
    await vi.waitFor(() =>
      expect(page().querySelector('app-submit-summary button')?.textContent?.trim()).toBe(
        'Try again',
      ),
    );
    await press('app-submit-summary button');

    const retry = http.expectOne('/api/v1/auth/setup');
    expect(retry.request.body).toEqual(first.request.body);
    expect(retry.request.headers.get('Idempotency-Key')).not.toBe(key);
  });
});
