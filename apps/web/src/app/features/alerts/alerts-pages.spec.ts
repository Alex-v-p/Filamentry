import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { provideLocationMocks } from '@angular/common/testing';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter, withComponentInputBinding } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import { forgetKeptSaves } from '../../core/saves/save-testing';
import { alertsRoutes } from './alerts.routes';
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

describe('the Alerts pages', () => {
  afterEach(() => forgetKeptSaves());

  async function open(url: string) {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([{ path: 'alerts', children: alertsRoutes }], withComponentInputBinding()),
        provideLocationMocks(),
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

    return { answer, page, button, harness };
  }

  it('shows the groups of the normal view and marks all with their periods', async () => {
    const { answer, page, button } = await open('/alerts');
    const open_ = row({ id: 'finish', title: 'Finish moved to 19:05', group: 'also' });

    await answer(INBOX, inbox([open_, row()]));
    await answer(WATCHED, watched);

    const headings = [...page().querySelectorAll('h2')].map((one) => one.textContent!.trim());

    expect(headings).toContain('Also today');
    expect(headings).toContain('Closed');
    expect(page().textContent).toContain('Camera is back');

    button('Mark all as seen')!.click();
    await answer(INBOX, inbox([open_, row()]));

    const sent = await answer('/api/v1/alerts/marks', {
      changed: 2,
      left_alone: [],
      event_id: 'event',
    });

    expect(sent.body).toEqual({
      items: [
        { id: 'finish', periods: 2 },
        { id: 'camera', periods: 2 },
      ],
      seen: true,
    });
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
    const detail = {
      ...row({
        id: 'strands',
        category: 'visual_failure',
        title: 'Possible loose strands',
        status: 'to_look_at',
        outcome: null,
        action: 'review',
        problem: 'loose_strands',
      }),
      pictures: [],
      print_of_alert: null,
      printer: null,
      found_by: 'recording',
      seen_in: 2,
      has_coverage: false,
      result_noted: null,
      pictures_kept_until: null,
    } as unknown as InboxDetail;

    await answer(`${INBOX}/strands`, detail);
    button('Looks fine')!.click();

    const sent = await answer('/api/v1/alerts/strands/answer', {});

    expect(sent.body).toEqual({ answer: 'dismissed' });
  });
});
