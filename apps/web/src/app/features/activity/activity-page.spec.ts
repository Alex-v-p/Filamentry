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
    expect(document.body.textContent).toContain('You can mute it again there.');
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
});
