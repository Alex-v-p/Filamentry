import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import { Clock } from '../../../core/format/clock';
import {
  cleanUpPage,
  find,
  setUpSurfaces,
  settle,
} from '../../../shared/ui/surface/surface-testing';
import { ConfirmList } from './confirm-list';

const SPOOL = { spool_id: 'black', label: 'Black A', code: 'B-04', colour_hex: '#000000' };

const WAITING = {
  attempt: {
    id: 'print-1',
    version: 3,
    label: 'Test clip',
    origin: 'observed',
    state: 'succeeded',
    contents: [],
    usage_lines: [],
    ended_by: '2026-01-15T18:30:00Z',
    ended_after: null,
    end_seen: true,
    is_demo: false,
  },
  basis: 'seen-basis',
  reason: null,
  lines: [{ spool: SPOOL, suggested_g: '21.540', origin: 'slicer', waste_missing: false }],
};

const LIST = {
  with_estimate: [WAITING],
  needs_number: [],
  takes: [{ spool: SPOOL, grams: '21.540' }],
  already_weighed: [],
  releases: [],
};

async function show(answer: object = LIST) {
  TestBed.configureTestingModule({
    providers: [
      provideHttpClient(),
      provideHttpClientTesting(),
      { provide: Clock, useValue: { now: signal(Date.parse('2026-01-15T20:00:00Z')) } },
    ],
  });
  await setUpSurfaces();

  const fixture = TestBed.createComponent(ConfirmList);
  const http = TestBed.inject(HttpTestingController);

  await settle();
  http.expectOne('/api/v1/printer/attempts/to-confirm').flush(answer);
  await settle();

  return { element: fixture.nativeElement as HTMLElement, http };
}

function press(root: Element, name: string): void {
  [...root.querySelectorAll('button')].find((one) => one.textContent.includes(name))!.click();
}

afterEach(() => cleanUpPage());

describe('prints to confirm', () => {
  it('shows the grams only with where they come from', async () => {
    const { element } = await show();

    expect(element.textContent).toContain('21.54 g');
    expect(element.textContent).toContain('Estimated by the slicer');
    expect(element.textContent).toContain('Takes 21.54 g off Black A.');
  });

  it('displays today in the shared date format and keeps Before for an unseen end', async () => {
    const { element } = await show({
      ...LIST,
      with_estimate: [
        WAITING,
        { ...WAITING, attempt: { ...WAITING.attempt, id: 'unseen', end_seen: false } },
      ],
    });

    const dates = [...element.querySelectorAll('app-time')];
    expect(dates[0].textContent?.trim()).toBe('Today, 19:30');
    expect(dates[1].parentElement?.textContent?.replace(/\s+/g, ' ').trim()).toBe(
      'Before today, 19:30',
    );
  });

  it('accepts exactly the rows that were shown, after asking', async () => {
    const { element, http } = await show();

    press(element, 'Accept all estimates (1)');
    await settle();
    http.expectNone('/api/v1/printer/attempts/accept-estimates');

    press(find('app-ask-dialog'), 'Accept it');
    await settle();

    const request = http.expectOne('/api/v1/printer/attempts/accept-estimates');

    expect(request.request.headers.get('Idempotency-Key')).toBeTruthy();
    expect(request.request.body).toEqual({
      prints: [{ attempt_id: 'print-1', version: 3, basis: 'seen-basis' }],
    });
  });

  it('sends no second request while nobody knows about the first', async () => {
    const { element, http } = await show();

    press(element, 'Accept all estimates (1)');
    await settle();
    press(find('app-ask-dialog'), 'Accept it');
    await settle();
    http.expectOne('/api/v1/printer/attempts/accept-estimates').error(new ProgressEvent('error'));
    await settle();

    press(element, 'Accept all estimates (1)');
    await settle();

    expect(document.querySelector('app-ask-dialog')).toBeNull();
    http.expectNone('/api/v1/printer/attempts/accept-estimates');
  });
});

it('shows what Confirm good will use even when a part rules out bulk acceptance', async () => {
  const { element } = await show({
    ...LIST,
    with_estimate: [],
    needs_number: [
      {
        ...WAITING,
        reason: 'part_not_recognised',
        lines: [{ ...WAITING.lines[0], suggested_g: null, estimate_g: '24' }],
      },
    ],
  });
  const row = element.querySelector('[data-row]')!;
  expect(row.textContent).toContain('≈24 g');
  expect(row.textContent).toContain('Estimated by the slicer');
  expect(row.textContent).toContain('A part isn’t recognised');
  expect(row.textContent).toContain('Confirm good');
  expect(element.textContent).not.toContain('Accept all estimates');
});
