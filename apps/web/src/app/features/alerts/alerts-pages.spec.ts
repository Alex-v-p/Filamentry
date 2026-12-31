import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { provideLocationMocks } from '@angular/common/testing';
import { type Provider, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter, withComponentInputBinding } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import { DemoState } from '../../core/demo/demo-state';
import { Clock } from '../../core/format/clock';
import { forgetKeptSaves } from '../../core/saves/save-testing';
import { PRINTER_STATUS_SOURCE } from '../../core/shell/shell-sources';
import { alertsRoutes } from './alerts.routes';
import { AlertActions } from './data/alert-actions';
import type { InboxDetail, InboxPage, InboxRow, Watched } from './data/alert-types';

const INBOX = '/api/v1/inbox';
const WATCHED = '/api/v1/inbox/watched';

const row = (changes: Partial<InboxRow> = {}): InboxRow => ({
  id: 'camera',
  kind: 'camera',
  category: 'camera_interrupted',
  problem: null,
  title: 'No camera picture for 10 min',
  text: 'From 18:16 to 18:26.',
  group: 'closed',
  status: 'closed_by_itself',
  outcome: 'camera_back',
  action: 'connection_details',
  action_subject: null,
  started_at: '2026-01-15T17:16:00Z',
  is_today: true,
  is_new: true,
  is_to_look_at: false,
  is_demo: false,
  periods: 2,
  attempt_id: null,
  subjects: [],
  picture: null,
  ...changes,
});

const inbox = (items: InboxRow[], changes: Partial<InboxPage> = {}): InboxPage => ({
  items,
  total: items.length,
  limit: 24,
  offset: 0,
  has_groups: true,
  kind_counts: [],
  to_look_at_count: 0,
  all_count: items.length,
  new_count: items.filter((item) => item.is_new).length,
  failures_while_muted: 0,
  period_total: items.length,
  has_any: true,
  as_of: '2026-01-15T17:31:00Z',
  ...changes,
});

const watched: Watched = {
  printer: { state: 'idle', since: null, paused_until: null },
  camera: { has_camera: true, is_fresh: true, last_picture_at: null },
  detection: { is_on: true, blocked_by: null, attempt_id: null },
  kinds: 9,
  muted: [],
};

const review = (changes: Partial<InboxDetail> = {}) =>
  ({
    ...row({
      id: 'strands',
      category: 'visual_failure',
      title: 'Possible loose strands',
      status: 'to_look_at',
      outcome: null,
      action: 'review',
      problem: 'loose_strands',
    }),
    answer: null,
    pictures: [],
    print_of_alert: null,
    printer: null,
    found_by: 'recording',
    seen_in: 2,
    has_coverage: false,
    result_noted: null,
    pictures_kept_until: null,
    ...changes,
  }) as InboxDetail;

const SEEN = '/api/v1/alerts/seen';
const ANSWER = '/api/v1/alerts/strands/answer';

function recordingClocks() {
  const now = Date.parse('2026-01-16T17:31:00Z');
  const recordedNow = Date.parse('2026-01-15T17:31:00Z');
  const usesFullDates = signal(false);
  const providers: Provider[] = [
    { provide: Clock, useValue: { now: signal(now) } },
    { provide: DemoState, useValue: { usesFullDates, showsMarks: signal(true) } },
    {
      provide: PRINTER_STATUS_SOURCE,
      useValue: { snapshot: signal({ clockOffsetMs: recordedNow - now }) },
    },
  ];

  return { providers, usesFullDates };
}

/** A button anywhere, also in a toast. */
const anyButton = (words: string) =>
  [...document.body.querySelectorAll('button')].find((one) => one.textContent!.trim() === words);

describe('the Alerts pages', () => {
  afterEach(() => forgetKeptSaves());

  async function open(url: string, extraProviders: Provider[] = []) {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([{ path: 'alerts', children: alertsRoutes }], withComponentInputBinding()),
        provideLocationMocks(),
        ...extraProviders,
      ],
    });

    const harness = await RouterTestingHarness.create(url);
    const http = TestBed.inject(HttpTestingController);

    TestBed.inject(Router).setUpLocationChangeListener();

    /** Waits for the request of a path, answers it and returns it. */
    const answer = async (path: string, body: object, status = 200) => {
      const request = await vi.waitFor(() => {
        const [found] = http.match((sent) => sent.url === path).filter((sent) => !sent.cancelled);

        expect(found).toBeDefined();

        return found;
      });

      request.flush(body, { status, statusText: status === 200 ? 'OK' : 'Refused' });
      harness.detectChanges();

      return request.request;
    };

    const page = () => harness.routeNativeElement!;

    const button = (words: string) =>
      [...page().querySelectorAll('button')].find((one) => one.textContent!.trim() === words);

    return { answer, page, button, harness, http };
  }

  it('shows the groups of the normal view and marks all as of the page snapshot', async () => {
    const { answer, page, button } = await open('/alerts');
    const open_ = row({
      id: 'finish',
      title: 'Expected finish moved from 19:16 to 19:05.',
      text: '',
      group: 'also',
    });

    await answer(INBOX, inbox([open_, row()]));
    await answer(WATCHED, watched);

    const headings = [...page().querySelectorAll('h2')].map((one) => one.textContent!.trim());

    expect(headings).toContain('Also today');
    expect(headings).toContain('Closed');
    expect(page().textContent).toContain('Camera is back');
    expect(page().textContent).toContain('Expected finish moved from 19:16 to 19:05.');

    button('Mark all as seen')!.click();

    const sent = await answer(SEEN, { changed: 2 });

    expect(sent.body).toEqual({ as_of: '2026-01-15T17:31:00Z' });
  });

  it('asks what the address says', async () => {
    const { answer } = await open('/alerts?kind=camera,failed&look=1');

    const request = await answer(INBOX, inbox([], { has_groups: false }));

    expect(request.params.getAll('kind')).toEqual(['printer_failure', 'camera']);
    expect(request.params.get('to_look_at')).toBe('true');
  });

  it('says that the alerts did not load', async () => {
    const { answer, page } = await open('/alerts');

    await answer(INBOX, { code: 'database_down', detail: 'The database is away.' }, 503);

    await vi.waitFor(() => expect(page().textContent).toContain('Alerts didn’t load'));
  });

  it('sends the answer of a review', async () => {
    const { answer, button } = await open('/alerts/strands');
    const detail = review();

    await answer(`${INBOX}/strands`, detail);
    button('Looks fine')!.click();

    const sent = await answer('/api/v1/alerts/strands/answer', {});

    expect(sent.body).toEqual({ answer: 'dismissed' });
  });

  it('uses the recording date in filtered rows and details, with the full date after switching source', async () => {
    const { providers, usesFullDates } = recordingClocks();
    const { answer, page, harness } = await open('/alerts?when=all&details=camera', providers);
    const camera = row({ is_demo: true });

    await answer(INBOX, inbox([camera], { has_groups: false }));
    await answer(WATCHED, watched);
    await answer(`${INBOX}/camera`, review({ ...camera, shown_periods: [], facts: {} }));

    const rowTime = () => page().querySelector('app-alert-row time')?.textContent;
    const detailTime = () => document.querySelector('app-alert-drawer time')?.textContent;

    await vi.waitFor(() => {
      expect(rowTime()).toBe('today, 18:16');
      expect(detailTime()).toBe('today, 18:16');
    });

    usesFullDates.set(true);
    harness.detectChanges();

    await vi.waitFor(() => {
      expect(rowTime()).toBe('Thu 15 Jan 2026, 18:16');
      expect(detailTime()).toBe('Thu 15 Jan 2026, 18:16');
    });
  });

  it('uses the same recording clock on a camera review', async () => {
    const { providers, usesFullDates } = recordingClocks();
    const { answer, page, harness } = await open('/alerts/strands', providers);

    await answer(`${INBOX}/strands`, review({ is_demo: true }));
    expect(page().querySelector('time')?.textContent).toBe('today, 18:16');

    usesFullDates.set(true);
    harness.detectChanges();
    expect(page().querySelector('time')?.textContent).toBe('Thu 15 Jan 2026, 18:16');
  });

  it('marks all 27 alerts in one tap from a 24-row page and keeps focus', async () => {
    const { answer, button, http } = await open('/alerts');
    const page = inbox(
      Array.from({ length: 24 }, (_, index) => row({ id: `alert-${index}` })),
      { new_count: 27 },
    );

    await answer(INBOX, page);
    await answer(WATCHED, watched);
    const mark = button('Mark all as seen')!;
    mark.focus();
    mark.click();

    const sent = await answer(SEEN, { changed: 27 });

    expect(sent.body).toEqual({ as_of: page.as_of });
    expect(document.activeElement).toBe(mark);
    expect(http.match((one) => one.url === INBOX && one.params.get('limit') === '200')).toEqual([]);
  });

  it('marks the old cutoff until the waiting alert is revealed', async () => {
    const { answer, button, harness } = await open('/alerts');
    const old = inbox([row()]);
    const arrival = row({ id: 'later', group: 'also' });
    const newCutoff = '2026-01-15T17:32:00Z';
    const previousScroll = window.scrollY;
    Object.defineProperty(window, 'scrollY', { value: 120, configurable: true });

    try {
      await answer(INBOX, old);
      await answer(WATCHED, watched);
      TestBed.inject(AlertActions).changed();
      harness.detectChanges();

      await answer(INBOX, inbox([arrival, row()], { as_of: newCutoff }));
      expect(button('1 new alert')).toBeDefined();

      button('Mark all as seen')!.click();
      const firstMark = await answer(SEEN, { changed: 1 });
      expect(firstMark.body).toEqual({ as_of: old.as_of });

      await answer(INBOX, inbox([arrival, row({ is_new: false })], { as_of: newCutoff }));
      button('1 new alert')!.click();
      harness.detectChanges();

      button('Mark all as seen')!.click();
      const secondMark = await answer(SEEN, { changed: 1 });
      expect(secondMark.body).toEqual({ as_of: newCutoff });
    } finally {
      Object.defineProperty(window, 'scrollY', { value: previousScroll, configurable: true });
    }
  });

  it('undoes a snapshot mark from its toast', async () => {
    const { answer, button, harness } = await open('/alerts');

    await answer(INBOX, inbox([row()]));
    await answer(WATCHED, watched);
    button('Mark all as seen')!.click();
    await answer(SEEN, { changed: 1, event_id: 'seen-snapshot' });

    await vi.waitFor(() => {
      harness.detectChanges();
      expect(anyButton('Undo')).toBeDefined();
    });
    anyButton('Undo')!.click();

    const undone = await answer('/api/v1/activity/seen-snapshot/undo', {
      event_id: 'undo-snapshot',
    });
    expect(undone.method).toBe('POST');
  });

  it('shows the buttons again without taking the old answer back, and offers Undo', async () => {
    const { answer, button, harness, http } = await open('/alerts/strands');

    await answer(`${INBOX}/strands`, review({ status: 'looks_fine', answer: 'dismissed' }));
    button('Change my answer')!.click();
    harness.detectChanges();

    expect(button('Looks fine')).toBeDefined();
    expect(http.match(ANSWER)).toEqual([]);

    button('I saw it too')!.click();

    const sent = await answer(ANSWER, {});

    expect(sent.body).toEqual({ answer: 'confirmed' });
    await vi.waitFor(() => expect(anyButton('Undo')).toBeDefined());
    anyButton('Undo')!.click();

    expect((await answer(ANSWER, {})).body).toEqual({ answer: 'dismissed' });
  });

  it('sends one answer at a time', async () => {
    const { answer, button, harness, http } = await open('/alerts/strands');

    await answer(`${INBOX}/strands`, review());
    button('Looks fine')!.click();
    harness.detectChanges();

    expect(button('I saw it too')!.getAttribute('aria-disabled')).toBe('true');

    button('I saw it too')!.click();

    await vi.waitFor(() => expect(http.match(ANSWER).length).toBe(1));
  });

  it('shows the answer of a muted alert', async () => {
    const { answer, page, button } = await open('/alerts/strands');

    await answer(`${INBOX}/strands`, review({ status: 'muted', answer: 'confirmed' }));

    expect(page().textContent).toContain('You saw it too');
    expect(button('Looks fine')).toBeUndefined();
  });

  it('shows the older rows of "Show 24 more", also further down the page', async () => {
    const { answer, page, button } = await open('/alerts');

    await answer(INBOX, inbox([row()], { total: 2 }));
    await answer(WATCHED, watched);
    Object.defineProperty(window, 'scrollY', { value: 500, configurable: true });

    try {
      button('Show 24 more')!.click();
      await answer(INBOX, inbox([row(), row({ id: 'older', title: 'An older outage' })]));

      expect(page().textContent).toContain('An older outage');
    } finally {
      Object.defineProperty(window, 'scrollY', { value: 0, configurable: true });
    }
  });

  it('says that an alert is gone', async () => {
    const { answer, page } = await open('/alerts/strands');

    await answer(`${INBOX}/strands`, { code: 'not_found', detail: 'Not found.' }, 404);

    await vi.waitFor(() => expect(page().textContent).toContain('Go to alerts'));
  });
});
