import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ApplicationRef, inputBinding } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { fakeSaving, forgetKeptSaves } from '../../../core/saves/save-testing';
import { FORM_SURFACES } from '../../../shared/ui/forms';
import { FakeSurfaces } from '../../../shared/ui/forms/fake-surfaces';
import { PhoneForm, Surfaces } from '../../../shared/ui/surface';
import type { FilamentSlots, SlotOut } from '../data/filament-types';
import { spoolRef } from '../weigh/weigh-testing';
import { SlotCard } from './slot-card';
import { openSlotDrawer } from './slot-drawer';
import { openSlotReviews } from './slot-reviews';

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

  function slotBoard(occupied: boolean, basis = 'shown-board'): FilamentSlots {
    const place = (channel: number | null, spool: SlotOut['spool'] = null): SlotOut => ({
      slot_kind: channel === null ? 'external' : 'feeder',
      channel,
      content: spool ? 'spool' : 'empty',
      since: null,
      since_unknown: false,
      amount: null,
      colour_note: null,
      in_use: false,
      is_before_running_print: false,
      spool,
    });
    return {
      source: 'own',
      printer_id: 'printer',
      now,
      basis,
      slots: [place(1, occupied ? black : null), place(2)],
      holder: place(null),
      active_channel: null,
      active_is_fresh: false,
      active_seen_at: null,
      has_unreported_slots: false,
    };
  }

  async function answerDrawer(board: FilamentSlots, offered = black): Promise<void> {
    await render();
    http
      .match(slotsUrl)
      .filter((request) => !request.cancelled)
      .forEach((request) => request.flush(board));
    await render();
    http
      .match('/api/v1/filament')
      .filter((request) => !request.cancelled)
      .forEach((request) =>
        request.flush({
          items: [{ spool: offered, amount: { net_g: null, certainty: 'unknown' } }],
        }),
      );
    await render();
  }

  async function open(slot: number | 'holder' = 2, occupied = false): Promise<void> {
    taps++;
    openSlotDrawer(TestBed.inject(Surfaces), { slot });
    await answerDrawer(slotBoard(occupied));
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
        { provide: PhoneForm, useFactory: () => ({ isPhone: () => true }) },
        { provide: FORM_SURFACES, useExisting: FakeSurfaces },
        ...fakeSaving().providers,
      ],
    });
    http = TestBed.inject(HttpTestingController);
    surfaces = TestBed.inject(FakeSurfaces);
    surfaces.isPhone.set(true);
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
    const time = pane.querySelector('input[inputmode="numeric"]');
    expect(time?.closest('section')?.textContent).toContain('Enter the time.');
    expect(pane.querySelector('app-submit-summary')?.textContent).toContain('Enter the time.');
    expect(document.activeElement).toBe(time);
  });

  it('scene 9 records an earlier swap, opens review on request and moves in five taps and one entry', async () => {
    const replacement = spoolRef({ id: 'black-b', label: 'Black B' });
    const clip = {
      attempt_id: 'clip',
      name: 'Test clip',
      from_spool: black,
      grams: '24',
      settlement_number: 1,
      channel: 2,
    };

    const board = slotBoard(false);
    const place: SlotOut = { ...board.slots[1], content: 'spool', spool: black };
    board.slots[1] = place;
    const card = TestBed.createComponent(SlotCard, {
      bindings: [
        inputBinding('place', () => place),
        inputBinding('printerId', () => board.printer_id),
        inputBinding('activeIsFresh', () => false),
      ],
    });
    card.componentInstance.changeRequested.subscribe(() =>
      openSlotDrawer(TestBed.inject(Surfaces), { slot: 2 }),
    );
    card.detectChanges();
    const title = (card.nativeElement as HTMLElement).querySelector<HTMLElement>('p.b')!;
    expect(title.textContent.trim()).toBe('Slot 2');
    expect(surfaces.current).toBeNull();
    taps++;
    title.click();
    await answerDrawer(board, replacement);

    await tap('Earlier');
    const drawer = surfaces.current!;
    const time = drawer.element.querySelector<HTMLInputElement>('input[inputmode="numeric"]')!;
    expect(time.readOnly).toBe(false);
    time.click();
    time.focus();
    await render();
    expect(surfaces.current).toBe(drawer);
    expect(document.activeElement).toBe(time);
    time.value = '1800';
    time.dispatchEvent(new Event('input'));
    await render();
    await tap('put in earlier');

    const slot = http.expectOne({ method: 'PUT', url: slotsUrl });
    expect(slot.request.body.since).toBe('2026-01-15T17:00:00.000Z');
    expect(slot.request.body.spool_id).toBe(replacement.id);
    expect(taps).toBe(3);
    slot.flush({
      changed: true,
      event_id: 'placed',
      since: slot.request.body.since,
      left: null,
      confirmed_prints: [clip],
      grams_can_move_to: replacement,
      reopened_prints: [],
    });
    await render();
    http.expectNone(reviewsUrl);
    expect(surfaces.current!.element.textContent).toContain('Undo');

    await tap('Review');
    http.expectOne(reviewsUrl).flush([
      {
        ...clip,
        review_id: 'old',
        slot_event_id: 'old-swap',
        name: 'Old print',
        attempt_id: 'old',
        to_spool_id: replacement.id,
        to_spool: replacement,
        provenance: 'slicer',
      },
      {
        ...clip,
        review_id: 'review',
        slot_event_id: 'placed',
        from_spool_id: black.id,
        to_spool_id: replacement.id,
        to_spool: replacement,
        provenance: 'slicer',
      },
    ]);
    await render();
    expect(surfaces.current!.element.textContent).not.toContain('Old print');
    expect(surfaces.current!.element.textContent).toContain('Channel 2');
    expect(surfaces.current!.element.textContent).toContain('≈24 g');

    await tap('Move to Black B');
    const answer = http.expectOne(`${reviewsUrl}/review/answer`);
    expect(answer.request.body).toEqual({
      attempt_id: 'clip',
      settlement_number: 1,
      decision: 'move',
      override_tokens: [],
    });
    expect(taps).toBe(5);
  });

  it('refreshes a refused slot choice and keeps the entered time for the next tap', async () => {
    await open();
    await tap('Earlier');
    const time = surfaces.current!.element.querySelector<HTMLInputElement>(
      'input[inputmode="numeric"]',
    )!;
    time.value = '1800';
    time.dispatchEvent(new Event('input'));
    await render();
    await tap('put in earlier');
    const first = http.expectOne({ method: 'PUT', url: slotsUrl });
    first.flush(
      {
        code: 'slot_changed',
        detail: 'A slot changed. Choose again.',
        context: {
          issues: [
            {
              code: 'slot_changed',
              field: 'content',
              kind: 'error',
              message: 'A slot changed. Choose again.',
            },
          ],
        },
      },
      { status: 409, statusText: 'Conflict' },
    );
    await render();
    expect(surfaces.current!.element.textContent).toContain('A slot changed. Choose again.');
    const refreshed = http.expectOne({ method: 'GET', url: slotsUrl });
    await tap('put in earlier');
    http.expectNone({ method: 'PUT', url: slotsUrl });
    refreshed.flush(slotBoard(true, 'fresh-board'));
    await render();
    expect(time.value).toBe('1800');
    await tap('Move Black A here and empty slot 1');
    expect(http.expectOne({ method: 'PUT', url: slotsUrl }).request.body).toMatchObject({
      basis: 'fresh-board',
      since: '2026-01-15T17:00:00.000Z',
      spool_id: black.id,
      move: true,
    });
  });

  it.each([true, false])(
    'shows an honest review when the evidence is current: %s',
    async (current) => {
      const other = spoolRef({ id: 'black-b', label: 'Black B' });
      openSlotReviews(TestBed.inject(Surfaces));
      await render();
      http.expectOne(reviewsUrl).flush([
        {
          review_id: 'review',
          attempt_id: 'clip',
          name: 'Test clip',
          settlement_number: 1,
          from_spool_id: black.id,
          from_spool: black,
          to_spool_id: other.id,
          to_spool: other,
          channel: 2,
          provenance: current ? 'manual' : null,
          grams: current ? null : '24',
        },
      ]);
      await render();
      const pane = surfaces.current!.element;
      expect(pane.textContent).toContain('Open print');
      expect(pane.textContent).not.toContain('24 g');
      if (current) {
        expect(pane.textContent).toContain('Grams unknown');
        expect(pane.textContent).toContain('More');
        await tap('Move it to Black B');
        expect(http.expectOne(`${reviewsUrl}/review/answer`).request.body).toEqual({
          attempt_id: 'clip',
          settlement_number: 1,
          decision: 'move',
          override_tokens: [],
        });
      } else {
        expect(pane.textContent).toContain('The print’s usage changed.');
        expect(pane.textContent).not.toContain('Move');
        expect(pane.textContent).not.toContain('More');
      }
    },
  );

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
