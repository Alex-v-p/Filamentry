import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { provideLocationMocks } from '@angular/common/testing';
import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import type { AiSettings } from '../../../core/ai/ai-state';
import type { components } from '../../../core/api/generated/api';
import { SessionStore } from '../../../core/auth/session-store';
import { PendingSaves } from '../../../core/saves/pending-saves';
import { forgetKeptSaves } from '../../../core/saves/save-testing';
import { button, press } from '../../settings/testing';
import { AiSettingsActions } from './ai-settings-actions';
import { AiSettingsPage } from './ai-settings-page';
import { RunRow } from './run-words';

const SETTINGS = '/api/v1/ai/settings';
const DETECTION = '/api/v1/ai/detection/page';
const LATEST = '/api/v1/ai/latest-runs';

const READY: AiSettings = {
  accept_ai_tags: false,
  ai_on: true,
  answers_on: true,
  background_expiry_s: 86_400,
  descriptions_on: false,
  has_sample_ai: false,
  meaning_on: true,
  node: {
    checked_at: '2026-01-15T17:10:00Z',
    embedding_model: 'Example meaning model',
    name: 'Example AI',
    picture_model: 'Example picture model',
    state: 'ready',
    state_since: null,
    test: null,
    text_model: 'Example text model',
  },
  parts: [
    { part: 'answers', is_on: true, blocked_by: null },
    { part: 'tags', is_on: true, blocked_by: null },
    { part: 'descriptions', is_on: false, blocked_by: null },
    { part: 'meaning', is_on: true, blocked_by: null },
    { part: 'detection', is_on: true, blocked_by: null },
  ],
  queue_limit: 50,
  run_timeout_s: 60,
  sample_ai_on: false,
  tags_for_new_models: true,
  tags_on: true,
  version: 3,
};

const RECORDED: components['schemas']['DetectionPage'] = {
  source: 'demo',
  switches: [{ source: 'demo', is_on: true, changed_at: null, blocked_by: null, version: 1 }],
  settings: { keep_recent_s: 600, persistence_s: 30, sensitivity: 'normal', version: 1 },
  model: {
    name: null,
    node_name: 'Example AI',
    state: 'ready',
    not_checking_since: null,
    changed_since_trial: false,
  },
  expected_sizes: {},
  recent_pictures: { count: 0, size_bytes: null },
  this_print: null,
  earlier_prints: [],
  trial: null,
};

const RUNNING: RunRow = {
  id: '36a8234d-5200-4b55-b751-74a7bc03b7d1',
  sort: 'tags',
  status: 'running',
  asked_at: '2026-01-15T17:16:00Z',
  started_at: '2026-01-15T17:16:01Z',
  finished_at: null,
  done: 0,
  total: 3,
  place: null,
  subject: null,
  stop_reason: null,
  button: 'cancel',
  button_off: null,
  sample: false,
};

const WAITING: RunRow = {
  ...RUNNING,
  id: 'b2788d9f-58e4-4af0-a362-97971cd8c27d',
  sort: 'description',
  status: 'queued',
  started_at: null,
  place: 1,
};

function stopped(run: RunRow): RunRow {
  return {
    ...run,
    status: 'cancelled',
    finished_at: '2026-01-15T17:17:00Z',
    stop_reason: 'ai_off',
    place: null,
    button: 'try_again',
    button_off: 'ai_off',
  };
}

async function openPage(settings = READY, detection = RECORDED, recent: RunRow[] = []) {
  TestBed.configureTestingModule({
    providers: [
      provideHttpClient(),
      provideHttpClientTesting(),
      provideLocationMocks(),
      provideRouter([{ path: 'settings/ai', component: AiSettingsPage }]),
      { provide: SessionStore, useValue: { state: signal('signed_in') } },
    ],
  });

  const harness = await RouterTestingHarness.create('/settings/ai');
  const http = TestBed.inject(HttpTestingController);
  const page = harness.routeNativeElement as HTMLElement;

  const answer = (path: string, value: object) => {
    http.expectOne((request) => request.method === 'GET' && request.url === path).flush(value);
  };

  const answerPage = (current: AiSettings, list: components['schemas']['LatestRuns']) => {
    answer(SETTINGS, current);
    answer(DETECTION, detection);
    answer(LATEST, list);
    harness.detectChanges();
  };

  const switches = () => [...page.querySelectorAll<HTMLButtonElement>('[role=switch]')];

  answerPage(settings, {
    running: [RUNNING],
    waiting: [WAITING],
    waiting_total: 1,
    stopped_by_ai_off: [],
    recent,
  });

  return { harness, http, page, switches, answerPage };
}

afterEach(() => {
  forgetKeptSaves();
  document.querySelectorAll('.cdk-overlay-container').forEach((element) => element.remove());
});

describe('AI settings and runs', () => {
  it('identifies an unconfigured connection without using its install name', async () => {
    const { page } = await openPage(
      {
        ...READY,
        ai_on: false,
        node: { ...READY.node, state: 'not_configured', name: 'Demo AI', checked_at: null },
      },
      {
        ...RECORDED,
        source: 'own',
        switches: [
          { source: 'own', is_on: false, blocked_by: 'not_set_up', changed_at: null, version: 1 },
        ],
      },
    );

    const setup = page.querySelector('[aria-labelledby="ai-setup"]');
    const inactive = page.querySelector('[aria-labelledby="needs-ai"]');

    expect(setup?.textContent).toContain('AI is not set up');
    expect(setup?.textContent).toContain('AI can answer questions');
    expect(setup?.querySelector('a[href="/guide#ai"]')).not.toBeNull();
    expect(inactive?.querySelectorAll('li')).toHaveLength(5);
    expect(inactive?.querySelector('[role=switch]')).toBeNull();
    expect(page.querySelectorAll('[role=switch]')).toHaveLength(1);
    expect(page.textContent).toContain('Needs AI.');
    expect(page.textContent).not.toContain('Demo AI');
  });

  it('offers the sample AI in the setup card when the example data is loaded', async () => {
    const { page } = await openPage({
      ...READY,
      ai_on: false,
      has_sample_ai: true,
      node: { ...READY.node, state: 'not_configured' },
    });

    const setup = page.querySelector('[aria-labelledby="ai-setup"]');

    expect(setup?.querySelector('button')?.textContent).toContain('Turn on the sample AI');
    expect(setup?.querySelector('a[href="/guide#ai"]')).toBeNull();
    expect(page.querySelectorAll('[role=switch]')).toHaveLength(1);
  });

  it('refuses 300 s and keeps it typed in the limits dialog (D8 criterion 11)', async () => {
    const { http } = await openPage();

    await press(button('Change limits'));

    const input = document.querySelectorAll<HTMLInputElement>(
      '.cdk-overlay-container input[inputmode=numeric]',
    )[1];

    input.value = '300';
    input.dispatchEvent(new Event('input'));
    await press(button('Save limits'));

    expect(document.body.textContent).toContain('Enter 5 to 240 s.');
    expect(input.value).toBe('300');
    http.expectNone((request) => request.method === 'PUT');
  });

  it('saves one changed limit in one tap while blank limits retain their stored values', async () => {
    const { http } = await openPage();
    await press(button('Change limits'));
    const inputs = document.querySelectorAll<HTMLInputElement>(
      'app-ai-limits-dialog input[inputmode=numeric]',
    );
    for (const [index, value] of ['', '120', ''].entries()) {
      inputs[index].value = value;
      inputs[index].dispatchEvent(new Event('input'));
    }

    await press(button('Save limits'));

    expect(http.expectOne({ method: 'PUT', url: SETTINGS }).request.body).toMatchObject({
      queue_limit: 50,
      run_timeout_s: 120,
      background_expiry_s: READY.background_expiry_s,
    });
  });

  it('keeps stopped waiting and running jobs visible after turning AI off (D8.20)', async () => {
    const { answerPage, harness, http, page, switches } = await openPage();

    await press(switches()[0]);

    expect(document.body.textContent).toContain(
      'Written answers, suggested tags by AI and search by meaning stop.',
    );
    http.expectNone((request) => request.method === 'PUT');

    await press(button('Turn AI off'));

    const save = await vi.waitFor(() => http.expectOne({ method: 'PUT', url: SETTINGS }));
    expect(save.request.body).toMatchObject({
      ai_on: false,
      tags_for_new_models: true,
      version: 3,
    });
    expect(save.request.headers.has('Idempotency-Key')).toBe(true);

    const off: AiSettings = {
      ...READY,
      ai_on: false,
      version: 4,
      node: { ...READY.node, state: 'switched_off' },
      parts: READY.parts.map((part) => ({ ...part, blocked_by: 'ai_off' })),
    };
    save.flush({
      settings: off,
      cancelled_run_ids: [RUNNING.id, WAITING.id],
      cancelled_runs: 2,
      event_id: '98cb92b7-1241-4f91-a25c-07bb936a57ae',
    });

    await vi.waitFor(() => {
      expect(document.body.textContent).toContain('AI is off');
    });
    harness.detectChanges();

    answerPage(off, {
      running: [],
      waiting: [],
      waiting_total: 0,
      stopped_by_ai_off: [stopped(RUNNING), stopped(WAITING)],
      recent: [],
    });

    expect(page.textContent?.match(/Stopped, AI was turned off/g)).toHaveLength(2);
    expect(page.textContent).toContain(
      'Only the recorded print. Its findings come with the recording.',
    );
    expect(page.textContent).toContain('Rules only.');
    expect(switches()[0].getAttribute('aria-checked')).toBe('false');

    const retries = [...page.querySelectorAll('button')].filter(
      (control) => control.textContent?.trim() === 'Try again',
    );
    expect(retries).toHaveLength(2);
    expect(retries.every((control) => control.getAttribute('aria-disabled') === 'true')).toBe(true);

    await press(button('Suggest tags'));

    const detail: components['schemas']['RunDetails'] = {
      ...stopped(RUNNING),
      model_name: 'Example text model',
      started_by: 'owner',
      drops_at: null,
      took_s: 59,
      used: [{ kind: 'model', count: 3 }],
      items: [],
      came_of_it: null,
      result: null,
      first_try_id: null,
    };
    http.expectOne(`/api/v1/ai/runs/${RUNNING.id}/details`).flush(detail);
    harness.detectChanges();

    const drawer = document.querySelector('.cdk-overlay-container app-ai-run-details');

    expect(drawer?.textContent).toContain('Stopped, AI was turned off');
    expect(drawer?.textContent).toContain('3 models');
    expect(drawer?.querySelector('app-ai-run-action button')?.getAttribute('aria-disabled')).toBe(
      'true',
    );
  });

  it('only enables automatic acceptance after the owner confirms', async () => {
    const { http, switches } = await openPage();
    const accept = switches().at(-1);

    await press(accept);
    http.expectNone((request) => request.method === 'PUT');
    await press(button('Keep asking me'));
    await vi.waitFor(() => expect(accept?.getAttribute('aria-disabled')).toBeNull());

    expect(accept?.getAttribute('aria-checked')).toBe('false');
    http.expectNone((request) => request.method === 'PUT');

    await press(accept);
    await press(button('Accept them'));

    const save = await vi.waitFor(() => http.expectOne({ method: 'PUT', url: SETTINGS }));

    expect(save.request.body).toMatchObject({ accept_ai_tags: true, version: 3 });
    expect(save.request.headers.has('Idempotency-Key')).toBe(true);
    save.flush({
      settings: { ...READY, accept_ai_tags: true, version: 4 },
      cancelled_run_ids: [],
      cancelled_runs: 0,
      event_id: null,
    });
  });

  it.each(['reply', 'look-up'])(
    'locks a retry until its replacement finishes (%s)',
    async (answer) => {
      const failed: RunRow = {
        ...RUNNING,
        sort: 'question',
        status: 'failed',
        button: 'try_again',
      };
      const { answerPage, harness, http } = await openPage(READY, RECORDED, [failed]);
      const retry = button('Try again for Written answer')!;
      const path = `/api/v1/ai/runs/${failed.id}/retry`;
      const nextId = 'c5634cea-4fb9-47a5-b76a-2bcedf9dd810';

      await press(retry);

      const queued: components['schemas']['RunOut'] = {
        id: nextId,
        correlation_id: nextId,
        created_at: failed.asked_at,
        error: null,
        error_code: null,
        feature: 'ask',
        finished_at: null,
        inputs: {},
        model_id: null,
        model_name: null,
        provider_kind: 'fake',
        retry_of: failed.id,
        sample: false,
        started_at: null,
        status: 'queued',
      };
      const request = http.expectOne({ method: 'POST', url: path });

      if (answer === 'reply') {
        request.flush(queued);
      } else {
        const key = request.request.headers.get('Idempotency-Key');
        request.error(new ProgressEvent('error'));
        const outcome = await vi.waitFor(() =>
          http.expectOne({ method: 'POST', url: `/api/v1/system/saves/${key}/outcome` }),
        );
        outcome.flush({ state: 'done', result: { id: nextId } });
      }

      await vi.waitFor(() => expect(document.body.textContent).toContain('Another try queued'));
      harness.detectChanges();

      expect(retry.getAttribute('aria-disabled')).toBe('true');
      await press(retry);
      http.expectNone({ method: 'POST', url: path });

      answerPage(READY, {
        running: [RUNNING],
        waiting: [{ ...WAITING, id: nextId, sort: 'question' }],
        waiting_total: 1,
        stopped_by_ai_off: [],
        recent: [failed],
      });

      expect(retry.getAttribute('aria-disabled')).toBe('true');
      await press(retry);
      http.expectNone({ method: 'POST', url: path });

      const refreshWithoutReplacement = () => {
        TestBed.inject(AiSettingsActions).changed();
        harness.detectChanges();
        answerPage(READY, {
          running: [RUNNING],
          waiting: [WAITING],
          waiting_total: 21,
          stopped_by_ai_off: [],
          recent: [failed],
        });

        return http.expectOne({ method: 'GET', url: `/api/v1/ai/runs/${nextId}` });
      };

      refreshWithoutReplacement().flush({ ...queued, status: 'running' });
      harness.detectChanges();
      expect(retry.getAttribute('aria-disabled')).toBe('true');
      await press(retry);
      http.expectNone({ method: 'POST', url: path });

      refreshWithoutReplacement().flush({ ...queued, status: 'succeeded' });
      harness.detectChanges();
      expect(retry.getAttribute('aria-disabled')).toBeNull();
    },
  );

  it('opens the limits dialog with the kept value from Open again after reload', async () => {
    const before = await openPage();
    const timeoutField = () =>
      document.querySelectorAll<HTMLInputElement>(
        'app-ai-limits-dialog input[inputmode=numeric]',
      )[1];

    await press(button('Change limits'));
    timeoutField().value = '120';
    timeoutField().dispatchEvent(new Event('input'));
    await press(button('Save limits'));

    const save = before.http.expectOne({ method: 'PUT', url: SETTINGS });
    const key = save.request.headers.get('Idempotency-Key');
    save.error(new ProgressEvent('error'));

    const keptKey = 'filamentry.unsettled.ai-limits';
    await vi.waitFor(() => expect(sessionStorage.getItem(keptKey)).toContain('120'));
    const kept = { ...sessionStorage };

    forgetKeptSaves();
    document.querySelectorAll('.cdk-overlay-container').forEach((element) => element.remove());
    Object.entries(kept).forEach(([name, value]) => sessionStorage.setItem(name, value));

    const { http } = await openPage();
    const outcome = await vi.waitFor(() =>
      http.expectOne({ method: 'POST', url: `/api/v1/system/saves/${key}/outcome` }),
    );
    outcome.flush({ state: 'closed' });

    const pending = TestBed.inject(PendingSaves);
    const unsaved = await vi.waitFor(() => {
      expect(pending.unsaved()).toHaveLength(1);
      return pending.unsaved()[0];
    });
    expect(timeoutField()).toBeUndefined();
    unsaved.reopen();

    await vi.waitFor(() => expect(timeoutField()?.value).toBe('120'));
    expect(TestBed.inject(Router).url).toBe('/settings/ai');
    http.expectNone({ method: 'PUT', url: SETTINGS });
  });

  it('shows the confirmed Use AI value while the sample AI is off', async () => {
    const { switches, page } = await openPage({
      ...READY,
      ai_on: false,
      ai_saved_on: true,
      has_sample_ai: true,
      node: { ...READY.node, state: 'not_configured' },
    });

    expect(switches()[0].getAttribute('aria-checked')).toBe('true');
    expect(switches()[0].getAttribute('aria-disabled')).toBe('true');
    expect(page.textContent).toContain('Turn on the sample AI');
  });

  it('shows a test outcome without exposing a provider diagnostic address', async () => {
    const address = 'http://example-ai.invalid';
    const { page } = await openPage({
      ...READY,
      node: {
        ...READY.node,
        test: {
          tested_at: RUNNING.asked_at,
          steps: [{ step: 'address', outcome: 'failed', reason: address, took_s: null }],
        },
      },
    });

    expect(page.textContent).toContain('Last connection test');
    expect(page.textContent).toContain('Failed');
    expect(page.textContent).not.toContain(address);
  });
});
