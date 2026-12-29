import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ApplicationRef } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { fakeSaving, forgetKeptSaves } from '../../../core/saves/save-testing';
import { FORM_SURFACES } from '../../../shared/ui/forms';
import { FakeSurfaces } from '../../../shared/ui/forms/fake-surfaces';
import { Surfaces } from '../../../shared/ui/surface';
import { spoolRef } from '../weigh/weigh-testing';
import { openSlotDrawer } from './slot-drawer';

const slotsUrl = '/api/v1/filament/slots';
const reviewsUrl = '/api/v1/filament/slot-reviews';
const now = '2026-01-15T17:16:00Z';
const black = spoolRef({ id: 'black-a', label: 'Black A' });

describe('quick slot placement', () => {
  let http: HttpTestingController;
  let surfaces: FakeSurfaces;
  let taps: number;

  async function render(): Promise<void> {
    TestBed.inject(ApplicationRef).tick();
    await vi.advanceTimersByTimeAsync(20);
    TestBed.inject(ApplicationRef).tick();
  }

  async function open(slot: number | 'holder' = 2, occupied = false): Promise<void> {
    const place = (channel: number | null, spool = null as typeof black | null) => ({
      slot_kind: channel === null ? 'external' : 'feeder',
      channel,
      content: spool ? 'spool' : 'empty',
      since: null,
      since_unknown: false,
      spool,
    });
    taps++;
    openSlotDrawer(TestBed.inject(Surfaces), { slot });
    await render();
    http
      .match(slotsUrl)
      .filter((request) => !request.cancelled)
      .forEach((request) =>
        request.flush({
          source: 'own',
          printer_id: 'printer',
          now,
          basis: 'shown-board',
          slots: [place(1, occupied ? black : null), place(2)],
          holder: place(null),
        }),
      );
    await render();
    http
      .match('/api/v1/filament')
      .filter((request) => !request.cancelled)
      .forEach((request) =>
        request.flush({ items: [{ spool: black, amount: { net_g: null, certainty: 'unknown' } }] }),
      );
    await render();
  }

  async function tap(label: string): Promise<void> {
    const button = [...surfaces.current!.element.querySelectorAll('button')].find((candidate) =>
      candidate.textContent?.trim().includes(label),
    );
    expect(button, label).toBeTruthy();
    taps++;
    button!.click();
    await render();
  }

  beforeEach(() => {
    vi.useFakeTimers({ now: Date.parse(now) });
    TestBed.configureTestingModule({
      providers: [
        provideRouter([]),
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: Surfaces, useExisting: FakeSurfaces },
        { provide: FORM_SURFACES, useExisting: FakeSurfaces },
        ...fakeSaving().providers,
      ],
    });
    http = TestBed.inject(HttpTestingController);
    surfaces = TestBed.inject(FakeSurfaces);
    taps = 0;
  });

  afterEach(() => {
    forgetKeptSaves();
    vi.useRealTimers();
  });

  it('puts a spool in a slot in two taps', async () => {
    await open();
    await tap('put in now');
    const save = http.expectOne({ method: 'PUT', url: slotsUrl });
    expect(save.request.body).toMatchObject({
      channel: 2,
      spool_id: black.id,
      move: false,
      basis: 'shown-board',
    });
    expect(taps).toBe(2);
  });

  it('moves an occupied spool to the holder in two taps', async () => {
    await open('holder', true);
    await tap('Move Black A here and empty slot 1');
    const save = http.expectOne({ method: 'PUT', url: slotsUrl });
    expect(save.request.body).toMatchObject({
      slot_kind: 'external',
      channel: null,
      spool_id: black.id,
      move: true,
    });
    expect(taps).toBe(2);
  });

  it('saves unknown contents and an unknown time in three taps', async () => {
    await open();
    await tap('Time unknown');
    await tap('Unknown spool');
    const save = http.expectOne({ method: 'PUT', url: slotsUrl });
    expect(save.request.body).toMatchObject({
      content: 'unknown',
      spool_id: null,
      since: null,
      since_unknown: true,
    });
    expect(taps).toBe(3);
  });

  it('explains a missing earlier time at the field and the action, with no write', async () => {
    await open();
    await tap('Earlier');
    await tap('Black A');
    http.expectNone({ method: 'PUT', url: slotsUrl });
    const pane = surfaces.current!.element;
    expect(pane.querySelector('app-time-field')?.textContent).toContain('Enter the time.');
    expect(pane.querySelector('app-submit-summary')?.textContent).toContain('Enter the time.');
    expect(document.activeElement).toBe(pane.querySelector('app-time-field input'));
  });

  it('records an earlier swap, opens review on request and moves in five taps and one entry', async () => {
    const old = spoolRef({ id: 'black-b', label: 'Black B' });
    const clip = {
      attempt_id: 'clip',
      name: 'Test clip',
      from_spool: old,
      grams: '24',
      settlement_number: 1,
      channel: 2,
    };

    await open();
    await tap('Earlier');
    const time = surfaces.current!.element.querySelector<HTMLInputElement>('app-time-field input')!;
    time.value = '18:00';
    time.dispatchEvent(new Event('input'));
    await render();
    await tap('put in earlier');

    const slot = http.expectOne({ method: 'PUT', url: slotsUrl });
    expect(slot.request.body.since).toBe('2026-01-15T17:00:00.000Z');
    expect(taps).toBe(3);
    slot.flush({
      changed: true,
      event_id: 'placed',
      since: slot.request.body.since,
      left: null,
      confirmed_prints: [clip],
      grams_can_move_to: black,
      reopened_prints: [],
    });
    await render();
    http.expectNone(reviewsUrl);
    expect(surfaces.current!.element.textContent).toContain('Undo');

    await tap('Review');
    http.expectOne(reviewsUrl).flush([
      {
        ...clip,
        review_id: 'review',
        from_spool_id: old.id,
        to_spool_id: black.id,
        to_spool: black,
        provenance: 'slicer',
      },
    ]);
    await render();
    expect(surfaces.current!.element.textContent).toContain('≈24 g');

    await tap('Move to Black A');
    const answer = http.expectOne(`${reviewsUrl}/review/answer`);
    expect(answer.request.body).toEqual({
      attempt_id: 'clip',
      settlement_number: 1,
      decision: 'move',
      override_tokens: [],
    });
    expect(taps).toBe(5);
  });

  it('keeps the choice after a colour warning and sends consent on a fresh key', async () => {
    await open();
    await tap('put in now');
    const first = http.expectOne({ method: 'PUT', url: slotsUrl });
    first.flush(
      {
        code: 'reported_colour',
        detail: 'The printer reports Red and you chose Black A.',
        context: {
          issues: [
            {
              code: 'reported_colour',
              message: 'The printer reports Red and you chose Black A.',
              kind: 'warning',
              token: 'reported-red',
            },
          ],
        },
      },
      { status: 409, statusText: 'Conflict' },
    );
    await render();
    expect(surfaces.current!.element.textContent).toContain('The printer reports Red');
    await tap('Do it anyway');
    const second = http.expectOne({ method: 'PUT', url: slotsUrl });
    expect(second.request.body).toEqual({
      ...first.request.body,
      override_tokens: ['reported-red'],
    });
    expect(second.request.headers.get('Idempotency-Key')).not.toBe(
      first.request.headers.get('Idempotency-Key'),
    );
  });
});
