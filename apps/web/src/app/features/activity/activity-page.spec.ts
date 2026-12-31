import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { provideLocationMocks } from '@angular/common/testing';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import { forgetKeptSaves } from '../../core/saves/save-testing';
import { activityRoutes } from './activity.routes';
import { daysAnswer, entry, group, undo } from './data/test-entries';

const DAYS = '/api/v1/activity/days';

const renamed = group([entry({ id: 'rename' })]);

const sample = group([
  entry({
    id: 'switch',
    sentence: [{ type: 'text', text: 'Turned “Accept AI tags by themselves” off' }],
    undo: undo({ availability: 'impossible', reason: 'sample_entry' }),
  }),
]);

describe('the Activity page', () => {
  afterEach(() => forgetKeptSaves());

  async function open(url: string) {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([{ path: 'activity', children: activityRoutes }]),
        provideLocationMocks(),
      ],
    });

    const harness = await RouterTestingHarness.create(url);
    const http = TestBed.inject(HttpTestingController);

    TestBed.inject(Router).setUpLocationChangeListener();

    /** Waits for the request of a path, answers it and returns it. */
    const answer = async (path: string, body: object) => {
      const request = await vi.waitFor(() => {
        const [found] = http.match((sent) => sent.url === path).filter((sent) => !sent.cancelled);

        expect(found).toBeDefined();

        return found;
      });

      request.flush(body);
      harness.detectChanges();

      return request.request;
    };

    const page = () => harness.routeNativeElement!;

    const button = (words: string) =>
      [...page().querySelectorAll('button')].find((one) => one.textContent!.trim() === words);

    return { answer, page, button, harness };
  }

  it.each(['attempt.logged', 'attempt.corrected'])(
    // Final phone decision 9: "Undo of a print in Activity asks once with its effects".
    'two Undo taps preview and use the current print step of %s and sign-ins stay behind a filter',
    async (action) => {
      const { answer, page, button, harness } = await open('/activity');
      const login = entry({
        id: 'login',
        action: 'auth.signed_in',
        sentence: [{ type: 'text', text: 'Signed in' }],
      });
      const print = entry({
        id: 'print-event',
        action,
        facts: { print_undo_id: 'step' },
        undo: undo({ availability: 'impossible', reason: 'not_offered' }),
      });
      await answer(DAYS, daysAnswer([group([login]), group([print])]));
      expect(page().textContent).not.toContain('Signed in');
      const http = TestBed.inject(HttpTestingController);
      button('Undo')!.click();
      harness.detectChanges();
      http.expectNone('/api/v1/printer/undo');
      await answer('/api/v1/activity/print-event/undo', {
        changes: {},
        facts: { detail: 'Black A goes back to 148 g.' },
      });
      const confirm = await vi.waitFor(() => {
        harness.detectChanges();
        const dialog = document.querySelector('app-undo-dialog')!;
        expect(dialog.textContent).toContain('Black A goes back to 148 g.');
        const button = [...dialog.querySelectorAll('button')].find(
          (b) => b.textContent?.trim() === 'Undo',
        );
        expect(button).toBeDefined();
        return button!;
      });
      http.expectNone('/api/v1/printer/undo');
      confirm.click();
      const back = await answer('/api/v1/printer/undo', {});
      expect(back.body).toEqual({ undo_id: 'step' });
      await answer(DAYS, daysAnswer([group([login]), group([{ ...print, facts: {} }])]));
      await vi.waitFor(() => {
        harness.detectChanges();
        expect(button('Undo')).toBeUndefined();
      });
      button('Show sign-ins')!.click();
      harness.detectChanges();
      expect(page().textContent).toContain('Signed in');
    },
  );

  it('offers Undo only where the server does, and says why where it can’t', async () => {
    const { answer, page } = await open('/activity');

    await answer(DAYS, daysAnswer([renamed, sample]));

    const rows = [...page().querySelectorAll('[data-entry]')];

    expect(rows[0].textContent).toContain('Undo');
    expect(rows[1].textContent).toContain('Can’t be undone: this is a sample entry.');
    expect(rows[1].querySelector('button')).toBeNull();
  });

  it('asks the server what the address says and writes the line above the results', async () => {
    const { answer, page } = await open('/activity?q=bracket&result=failed');

    const request = await answer(DAYS, daysAnswer([renamed]));

    expect(request.params.get('q')).toBe('bracket');
    expect(request.params.getAll('result')).toEqual(['failed']);
    expect(page().querySelector('[data-result-line]')!.textContent).toContain('1 entry');
    expect(page().querySelector('[data-result-line]')!.textContent).toContain(
      'with “bracket”, failed',
    );
  });

  it('offers what is left without the Result filter when nothing is found', async () => {
    const { answer, page } = await open('/activity?q=hook&result=failed');

    await answer(DAYS, daysAnswer([]));
    await answer(DAYS, daysAnswer([renamed, sample]));

    expect(page().textContent).toContain('No entries with “hook”, failed');
    expect(page().textContent).toContain('There are 2 other entries with “hook”.');
    expect(page().textContent).toContain('Show those 2');
  });

  it('shows the effect before anything changes', async () => {
    const { answer, button, harness } = await open('/activity');

    await answer(DAYS, daysAnswer([renamed]));
    button('Undo')!.click();
    harness.detectChanges();

    await answer('/api/v1/activity/rename/undo', {
      changes: { name: { from: 'Desk grommet', to: 'Grommet' } },
      facts: {},
    });

    // The title is there while the window still loads, so this waits for the effect itself.
    await vi.waitFor(() =>
      expect(document.body.textContent).toContain('Desk grommet back to Grommet'),
    );
    expect(document.body.textContent).toContain('Undo this change?');
    expect(document.body.textContent).toContain('Keep it');
  });

  it('leads from the time of a correction to that entry', async () => {
    const corrected = group([
      entry({
        id: 'weighing',
        undo: undo({
          availability: 'impossible',
          reason: 'corrected',
          by_event_id: 'rename',
          by_occurred_at: '2026-01-15T17:05:00Z',
        }),
      }),
    ]);
    const { answer, page } = await open('/activity');

    await answer(DAYS, daysAnswer([renamed, corrected]));

    const time = page().querySelector<HTMLElement>('[data-reason-entry]')!;

    expect(time.textContent).toBe('18:05');
    time.click();
    expect(document.activeElement?.textContent).toContain('Renamed Desk grommet');
  });

  it('says why a mute can’t come back, and where to mute the kind again', async () => {
    const turnedOn = group([entry({ id: 'turned-on', topic: 'alerts' })]);
    const { button, answer, harness } = await open('/activity');
    const http = TestBed.inject(HttpTestingController);

    await answer(DAYS, daysAnswer([turnedOn]));
    button('Undo')!.click();
    harness.detectChanges();

    const preview = await vi.waitFor(() =>
      http.expectOne((sent) => sent.url === '/api/v1/activity/turned-on/undo'),
    );

    preview.flush(
      {
        title: 'This conflicts with the current state',
        status: 409,
        code: 'cannot_be_undone',
        detail: 'This can’t be undone any more.',
        context: {
          reason: 'mute_end_passed',
          kind_now: {
            muted: false,
            muted_until: null,
            until_attempt_id: null,
            now: '2026-01-15T17:35:00Z',
          },
        },
      },
      { status: 409, statusText: 'Conflict' },
    );

    await vi.waitFor(() =>
      expect(document.body.textContent).toContain(
        'Can’t be undone: the time it was muted for has passed.',
      ),
    );
    expect(document.body.textContent).toContain(
      'You can mute it again under Which alerts you get.',
    );
    expect(document.body.textContent).toContain('Which alerts you get');
  });

  it('never sends an undo again that got no answer', async () => {
    const { answer, button, harness } = await open('/activity');
    const http = TestBed.inject(HttpTestingController);

    await answer(DAYS, daysAnswer([renamed]));
    button('Undo')!.click();
    harness.detectChanges();
    await answer('/api/v1/activity/rename/undo', { changes: {}, facts: {} });

    const confirm = await vi.waitFor(() => {
      const found = [...document.querySelectorAll('.cdk-overlay-container button')].find(
        (one) => one.textContent!.trim() === 'Undo',
      );

      expect(found).toBeDefined();

      return found as HTMLElement;
    });

    confirm.click();
    http
      .expectOne((sent) => sent.method === 'POST' && sent.url.endsWith('/rename/undo'))
      .error(new ProgressEvent('error'));

    await vi.waitFor(() => expect(document.body.textContent).toContain('It may have worked.'));
    expect(document.body.textContent).not.toContain('Nothing was changed');
    http.expectNone((sent) => sent.method === 'POST' && sent.url.endsWith('/rename/undo'));
  });

  /** Presses Undo in the row and in the window. */
  async function undoFrom(
    page: Awaited<ReturnType<typeof open>>,
    eventId: string,
    refusal?: { reason: string },
  ) {
    const row = page.page().querySelector(`[data-entry="${eventId}"]`)!;

    [...row.querySelectorAll('button')].find((one) => one.textContent!.trim() === 'Undo')!.click();
    page.harness.detectChanges();
    await page.answer(`/api/v1/activity/${eventId}/undo`, { changes: {}, facts: {} });

    const confirm = await vi.waitFor(() => {
      const found = [...document.querySelectorAll<HTMLElement>('.cdk-overlay-container button')];
      const button = found.find((one) => one.textContent!.trim() === 'Undo');

      expect(button).toBeDefined();

      return button!;
    });

    confirm.click();

    const sent = TestBed.inject(HttpTestingController).expectOne(
      (one) => one.method === 'POST' && one.url.endsWith(`/${eventId}/undo`),
    );

    if (refusal) {
      sent.flush(
        {
          title: 'Conflict',
          status: 409,
          code: 'cannot_be_undone',
          detail: 'No.',
          about_key: true,
          context: refusal,
        },
        { status: 409, statusText: 'Conflict' },
      );
    }

    return sent;
  }

  const rowsOf = (page: HTMLElement) =>
    [...page.querySelectorAll('[data-entry]')].map((row) => row.getAttribute('data-entry'));

  const at = (id: string, time: string, changes: Parameters<typeof entry>[0] = {}) =>
    group([entry({ id, occurred_at: time, recorded_at: time, ...changes })]);

  it('explains a disk refusal at Undo and offers Storage', async () => {
    const saved = at('saved', '2026-01-15T16:01:00Z');
    const opened = await open('/activity');

    await opened.answer(DAYS, daysAnswer([saved]));
    (await undoFrom(opened, 'saved')).flush(
      { code: 'disk_full', detail: 'The disk is full.', about_key: true },
      { status: 409, statusText: 'Conflict' },
    );

    await vi.waitFor(() => {
      const summary = document.querySelector('app-undo-dialog app-submit-summary');
      expect(summary?.textContent).toContain('The disk is full.');
      expect(summary?.querySelector('a')?.getAttribute('href')).toBe('/storage');
    });
  });

  it('keeps an earlier undo in the list after the next one', async () => {
    const a = at('a', '2026-01-15T16:01:00Z');
    const b = at('b', '2026-01-15T16:02:00Z');
    const undidA = at('undid-a', '2026-01-15T17:01:00Z');
    const undidB = at('undid-b', '2026-01-15T17:02:00Z');
    const opened = await open('/activity');

    await opened.answer(DAYS, daysAnswer([b, a]));
    (await undoFrom(opened, 'a')).flush({ event_id: 'undid-a', changes: {}, facts: {} });
    await opened.answer(DAYS, daysAnswer([undidA, b, a]));
    await vi.waitFor(() => expect(rowsOf(opened.page())).toEqual(['undid-a', 'b', 'a']));

    (await undoFrom(opened, 'b')).flush({ event_id: 'undid-b', changes: {}, facts: {} });
    await opened.answer(DAYS, daysAnswer([undidB, undidA, b, a]));

    await vi.waitFor(() => {
      opened.harness.detectChanges();
      expect(rowsOf(opened.page())).toEqual(['undid-b', 'undid-a', 'b', 'a']);
    });
  });

  it('reads the list again after a refusal, so that the row says why', async () => {
    const weighed = at('weighed', '2026-01-15T16:01:00Z');
    const refused = at('weighed', '2026-01-15T16:01:00Z', {
      undo: undo({ availability: 'impossible', reason: 'mute_ended' }),
    });
    const opened = await open('/activity');

    await opened.answer(DAYS, daysAnswer([weighed]));
    await undoFrom(opened, 'weighed', { reason: 'mute_ended' });
    await opened.answer(DAYS, daysAnswer([refused]));

    await vi.waitFor(() => {
      opened.harness.detectChanges();
      expect(opened.page().textContent).toContain('this mute has already ended');
    });
  });

  it('loads older parts until the entry that undid this one is there', async () => {
    const undone = at('undone', '2026-01-15T16:01:00Z', {
      undo: undo({
        availability: 'undone',
        by_event_id: 'far',
        by_occurred_at: '2026-01-02T10:00:00Z',
      }),
    });
    const far = at('far', '2026-01-02T10:00:00Z', {
      sentence: [{ type: 'text', text: 'Undid something' }],
    });
    const opened = await open('/activity?q=desk');

    await opened.answer(DAYS, daysAnswer([undone]));
    opened.page().querySelector<HTMLElement>('[data-undone]')!.click();
    await opened.answer('/api/v1/activity/far', {
      event: far.steps[0],
      related: [],
      related_total: 0,
    });
    // Without the filters it is a part further down.
    await opened.answer(DAYS, daysAnswer([undone], { older: 'place' }));

    const request = await opened.answer(DAYS, daysAnswer([far]));

    expect(request.params.get('before')).toBe('place');
    await vi.waitFor(() => {
      opened.harness.detectChanges();
      expect(document.activeElement?.textContent).toContain('Undid something');
    });
  });

  it('shows an entry that was written after the list was read, also without filters', async () => {
    const undone = at('undone', '2026-01-15T16:01:00Z', {
      undo: undo({
        availability: 'undone',
        by_event_id: 'late',
        by_occurred_at: '2026-01-15T17:02:00Z',
      }),
    });
    const late = at('late', '2026-01-15T17:02:00Z', {
      sentence: [{ type: 'text', text: 'Undid it just now' }],
    });
    const opened = await open('/activity');

    await opened.answer(DAYS, daysAnswer([undone]));
    opened.page().querySelector<HTMLElement>('[data-undone]')!.click();
    await opened.answer('/api/v1/activity/late', {
      event: late.steps[0],
      related: [],
      related_total: 0,
    });
    await opened.answer(DAYS, daysAnswer([late, undone]));

    await vi.waitFor(() => {
      opened.harness.detectChanges();
      expect(document.activeElement?.textContent).toContain('Undid it just now');
    });
  });

  it('keeps the filters and says so when an entry can’t be shown', async () => {
    const undone = at('undone', '2026-01-15T16:01:00Z', {
      undo: undo({
        availability: 'undone',
        by_event_id: 'gone',
        by_occurred_at: '2026-01-15T17:02:00Z',
      }),
    });
    const opened = await open('/activity?q=desk');
    const http = TestBed.inject(HttpTestingController);

    await opened.answer(DAYS, daysAnswer([undone]));
    opened.page().querySelector<HTMLElement>('[data-undone]')!.click();
    http
      .expectOne('/api/v1/activity/gone')
      .flush(
        { title: 'Not found', status: 404, code: 'not_found', detail: 'No.' },
        { status: 404, statusText: 'Not Found' },
      );

    await vi.waitFor(() =>
      expect(document.body.textContent).toContain('That entry can’t be shown.'),
    );
    expect(TestBed.inject(Router).url).toContain('q=desk');
  });

  it.fails('A2: keeps the focus on the button when older entries fail', async () => {
    const opened = await open('/activity');
    const http = TestBed.inject(HttpTestingController);

    await opened.answer(DAYS, daysAnswer([renamed], { older: 'place' }));

    const button = opened.button('Show older')!;
    const fail = async () => {
      const request = await vi.waitFor(() => http.expectOne((sent) => sent.url === DAYS));

      request.error(new ProgressEvent('error'));
      await vi.waitFor(() => {
        opened.harness.detectChanges();
        expect(button.textContent!.trim()).toBe('Try again');
      });
    };

    button.focus();
    button.click();
    await fail();
    button.click();
    await fail();

    expect(button.isConnected).toBe(true);
    expect(document.activeElement).toBe(button);
  });
});
