import { provideHttpClient } from '@angular/common/http';
import {
  HttpTestingController,
  TestRequest,
  provideHttpClientTesting,
} from '@angular/common/http/testing';
import { ApplicationRef } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { FakeLookUps, fakeSaving, forgetKeptSaves } from '../../../core/saves/save-testing';
import { FakeSurfaces } from '../../../shared/ui/forms/fake-surfaces';
import { FORM_SURFACES } from '../../../shared/ui/forms';
import { Surfaces } from '../../../shared/ui/surface';
import type { FilamentSlots, SlotAddress, SlotOut } from '../data/filament-types';
import type { SpoolRow } from '../picker/spool-options';
import { amount, weighing } from '../text/test-amounts';
import { spoolRef } from '../weigh/weigh-testing';
import { openSlotDrawer } from './slot-drawer';
import type { ConfirmedPrint, SlotChanged, SlotPreview } from './slot-types';

const SLOTS_URL = '/api/v1/filament/slots';
const REVIEWS = '/api/v1/filament/slot-reviews';
const NOW = '2026-01-15T17:16:00Z';

const blackA = spoolRef({ id: 'spool-a', label: 'Black A', code: 'B-01' });
const blackC = spoolRef({ id: 'spool-c', label: 'Black C', code: 'B-03' });
const blackD = spoolRef({ id: 'spool-d', label: 'Black D', code: 'B-04' });

function row(spool = blackA): SpoolRow {
  return {
    spool,
    brand: null,
    amount: amount(),
    reserved_plates: 0,
    cannot_be_used_up: null,
    last_weighing: weighing(),
    needs_weighing: false,
    why_not_free: null,
    is_before_running_print: false,
    slot: null,
  };
}

function place(channel: number | null, spool: SlotOut['spool'] = null): SlotOut {
  return {
    amount: spool ? amount() : null,
    channel,
    colour_note: null,
    content: spool ? 'spool' : 'empty',
    in_use: false,
    is_before_running_print: false,
    since: null,
    since_unknown: false,
    slot_kind: channel === null ? 'external' : 'feeder',
    spool,
  };
}

const SLOTS: FilamentSlots = {
  active_channel: null,
  active_is_fresh: false,
  active_seen_at: null,
  has_unreported_slots: false,
  holder: place(null),
  now: NOW,
  printer_id: 'printer-1',
  slots: [place(1, blackA), place(2), place(3), place(4)],
  source: 'own',
};

const NOTHING_LEFT: SlotPreview = {
  leaves: null,
  prints: [],
  spools: [],
  confirmed_prints_that_stay: [],
};

const FROM_SLOT_1: SlotPreview = {
  ...NOTHING_LEFT,
  leaves: { slot_kind: 'feeder', channel: 1 },
};

const TEST_CLIP: ConfirmedPrint = {
  attempt_id: 'print-1',
  name: 'Test clip',
  started_at: '2026-01-15T09:00:00Z',
  grams: '7',
  settlement_number: 2,
  from_spool: blackA,
  channel: 1,
};

function changed(changes: Partial<SlotChanged> = {}): SlotChanged {
  return {
    changed: true,
    confirmed_prints: [],
    event_id: 'event-1',
    grams_can_move_to: null,
    issues: [],
    left: null,
    reopened_prints: [],
    since: NOW,
    slot: { slot_kind: 'feeder', channel: 1 },
    ...changes,
  };
}

describe('the slot drawer', () => {
  let http: HttpTestingController;
  let surfaces: FakeSurfaces;
  let lookUps: FakeLookUps;

  /** Black D can only be found once it was added. */
  let rows: SpoolRow[];

  const current = () => surfaces.current!.element;
  const labels = () => [...current().querySelectorAll('label')];
  const radio = (text: string) =>
    labels()
      .find((label) => label.textContent?.includes(text))!
      .querySelector('input')!;

  async function settle(ms = 0): Promise<void> {
    await vi.advanceTimersByTimeAsync(ms);
    TestBed.inject(ApplicationRef).tick();
    await vi.advanceTimersByTimeAsync(20);

    http
      .match(({ method, url }) => method === 'GET' && url === '/api/v1/filament')
      .filter((request) => !request.cancelled)
      .forEach((request) => request.flush({ items: rows, total: rows.length }));
    TestBed.inject(ApplicationRef).tick();
    await vi.advanceTimersByTimeAsync(20);
  }

  async function open(slot: SlotAddress = 1, slots = SLOTS): Promise<HTMLElement> {
    openSlotDrawer(TestBed.inject(Surfaces), { slot, detailed: true });
    http
      .match(({ method, url }) => method === 'GET' && url === SLOTS_URL)
      .filter((request) => !request.cancelled)
      .forEach((request) => request.flush(slots));
    await settle();

    return current();
  }

  async function press(label: string, element = current()): Promise<void> {
    [...element.querySelectorAll('button')]
      .find((button) => button.textContent?.trim().startsWith(label))!
      .click();
    await settle();
  }

  /** The fake shows one surface at a time, so the list hides the drawer for a moment. */
  async function pick(drawer: HTMLElement, choose: (list: HTMLElement) => void): Promise<void> {
    const below = surfaces.current;

    drawer.querySelector<HTMLElement>('app-spool-picker button')!.click();
    await settle();
    choose(current());
    await settle();
    surfaces.current ??= below;
    await settle(300);
  }

  const option = (name: string) => (list: HTMLElement) =>
    [...list.querySelectorAll<HTMLElement>('[role=option]')]
      .find((one) => one.textContent?.includes(name))!
      .click();

  async function answerPreview(preview = NOTHING_LEFT): Promise<void> {
    http
      .match(`${SLOTS_URL}/preview`)
      .filter((request) => !request.cancelled)
      .forEach((request) => request.flush(preview));
    await settle();
  }

  async function openReview(toSpool: typeof blackC): Promise<void> {
    await press('Review');
    http.expectOne(REVIEWS).flush([
      {
        ...TEST_CLIP,
        review_id: 'old',
        slot_event_id: 'unrelated',
        from_spool_id: blackA.id,
        to_spool_id: toSpool.id,
        to_spool: toSpool,
        provenance: 'manual',
      },
      {
        ...TEST_CLIP,
        review_id: 'review-1',
        slot_event_id: 'event-1',
        from_spool_id: blackA.id,
        to_spool_id: toSpool.id,
        to_spool: toSpool,
        provenance: 'manual',
      },
    ]);
    await settle();
    expect(current().textContent).not.toContain('Move all');
    expect(current().textContent?.match(/Test clip/g)).toHaveLength(1);
  }

  const saves = (): TestRequest[] =>
    http.match(({ method, url }) => method === 'PUT' && url === SLOTS_URL);

  beforeEach(() => {
    vi.useFakeTimers({ now: Date.parse(NOW) });
    rows = [row(blackA), row(blackC)];
    const saving = fakeSaving();
    lookUps = saving.lookUps;
    TestBed.configureTestingModule({
      providers: [
        provideRouter([]),
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: Surfaces, useExisting: FakeSurfaces },
        { provide: FORM_SURFACES, useExisting: FakeSurfaces },
        ...saving.providers,
      ],
    });
    http = TestBed.inject(HttpTestingController);
    surfaces = TestBed.inject(FakeSurfaces);
  });

  afterEach(() => {
    forgetKeptSaves();
    vi.useRealTimers();
  });

  it.each([3, 'holder'] as const)(
    'moves a spool out of its slot into %s only after the owner says so',
    async (slot) => {
      const drawer = await open(slot);

      await pick(drawer, option('Black A'));
      await answerPreview(FROM_SLOT_1);
      await press('Save change', drawer);
      expect(saves()).toHaveLength(0);

      radio('Move Black A to').click();
      await settle();
      await press('Save change', drawer);

      const [save] = saves();

      expect(save.request.body).toMatchObject({
        printer_id: 'printer-1',
        slot_kind: slot === 'holder' ? 'external' : 'feeder',
        channel: slot === 'holder' ? null : slot,
        spool_id: 'spool-a',
        move: true,
      });
    },
  );

  it('keeps what was sent until the result is known', async () => {
    const drawer = await open();

    await pick(drawer, option('Black C'));
    await answerPreview();
    await press('Save change', drawer);

    const [first] = saves();

    first.flush(null, { status: 503, statusText: 'Unavailable' });
    await settle();

    expect(radio('Just now').disabled).toBe(true);
    drawer.querySelector<HTMLElement>('app-spool-picker button')!.click();
    await settle();
    expect(current()).toBe(drawer);

    lookUps.answer = { state: 'done', result: changed() };
    await press('Check again', drawer);

    expect(lookUps.asked).toContain(first.request.headers.get('Idempotency-Key'));
    expect(saves()).toHaveLength(0);
  });

  it('can send a move without an answer again after the drawer was closed', async () => {
    const drawer = await open(3);

    await pick(drawer, option('Black A'));
    await answerPreview(FROM_SLOT_1);
    radio('Move Black A to').click();
    await settle();
    await press('Save change', drawer);

    const [first] = saves();

    first.flush(null, { status: 503, statusText: 'Unavailable' });
    await settle();
    surfaces.current!.ref.close();
    await settle();

    const reopened = await open(3);

    lookUps.answer = { state: 'done', result: changed() };
    await press('Check again', reopened);

    expect(lookUps.asked).toContain(first.request.headers.get('Idempotency-Key'));
    expect(saves()).toHaveLength(0);
  });

  it('saves an added spool before its name is read, and keeps a later choice', async () => {
    const drawer = await open();
    const below = surfaces.current;

    drawer.querySelector<HTMLElement>('app-spool-picker button')!.click();
    await settle();

    const search = current().querySelector('input')!;

    search.value = 'Blakc D';
    search.dispatchEvent(new Event('input'));
    await settle();
    await press('Add a spool called');
    rows = [...rows, row(blackD)];
    surfaces.current!.ref.close({ spoolId: 'spool-d' });
    surfaces.current = below;
    await settle();

    const name = http.expectOne('/api/v1/spools/spool-d');

    await pick(drawer, option('Black C'));
    name.flush({ label: 'Black D' });
    await settle();
    await answerPreview();
    await press('Save change', drawer);

    expect(saves()[0].request.body).toMatchObject({ spool_id: 'spool-c' });
  });

  it('offers to move the grams of a confirmed print to the spool that was saved', async () => {
    const drawer = await open();

    await pick(drawer, option('Black C'));
    await answerPreview();
    await press('Save change', drawer);
    saves()[0].flush(changed({ confirmed_prints: [TEST_CLIP], grams_can_move_to: blackC }));
    await settle();

    expect(current().textContent).toContain('1 print may have used a different spool');
    http.expectNone(`${SLOTS_URL}/late-swap`);
    await openReview(blackC);
    await press('Move to Black C');

    expect(http.expectOne(`${REVIEWS}/review-1/answer`).request.body).toEqual({
      attempt_id: 'print-1',
      settlement_number: 2,
      decision: 'move',
      override_tokens: [],
    });
  });

  it('offers the grams to the spool from before when the saved one went in later', async () => {
    const drawer = await open();

    await pick(drawer, option('Black A'));
    await answerPreview();
    await press('Save change', drawer);
    saves()[0].flush(changed({ confirmed_prints: [TEST_CLIP], grams_can_move_to: blackC }));
    await settle();

    await openReview(blackC);
    const words = current().textContent!.replace(/\s+/g, ' ');

    expect(words).toContain('Test clip');
    expect(words).toContain('7 g on Black A');
    expect(words).toContain('Black C may have been used.');
    await press('Move to Black C');
    expect(http.expectOne(`${REVIEWS}/review-1/answer`).request.body.decision).toBe('move');
  });

  it('moves nothing when the owner leaves it', async () => {
    const drawer = await open();

    await pick(drawer, option('Black A'));
    await answerPreview();
    await press('Save change', drawer);
    saves()[0].flush(changed({ confirmed_prints: [TEST_CLIP], grams_can_move_to: blackC }));
    await settle();
    await press('Close');

    expect(surfaces.current).toBeNull();
    http.expectNone(`${SLOTS_URL}/late-swap`);
    http.expectNone(`${REVIEWS}/review-1/answer`);
  });

  it('says before saving which confirmed prints stay, and saves without a question', async () => {
    const drawer = await open();

    await pick(drawer, option('Slot is empty'));
    await answerPreview({ ...NOTHING_LEFT, confirmed_prints_that_stay: [TEST_CLIP] });

    expect(drawer.textContent).toContain(
      'Test clip is confirmed with 7 g on Black A, and that stays.',
    );

    await press('Save change', drawer);
    saves()[0].flush(changed());
    await settle();

    expect(surfaces.current).toBeNull();
  });

  it('names an added spool, not the one that was picked before it', async () => {
    const drawer = await open();
    const below = surfaces.current;

    await pick(drawer, option('Black C'));
    await answerPreview();

    // "Add a spool called …" in the list opens the add drawer.
    drawer.querySelector<HTMLElement>('app-spool-picker button')!.click();
    await settle();

    const search = current().querySelector('input')!;

    search.value = 'Blakc D';
    search.dispatchEvent(new Event('input'));
    await settle();
    await press('Add a spool called');
    rows = [...rows, row(blackD)];
    surfaces.current!.ref.close({ spoolId: 'spool-d' });
    await settle();
    http.expectOne('/api/v1/spools/spool-d').flush({ label: 'Black D' });
    surfaces.current = below;
    await settle(300);
    await answerPreview();
    await press('Save change', drawer);

    const [save] = saves();

    expect(save.request.body).toMatchObject({ spool_id: 'spool-d' });
    save.flush(changed({ confirmed_prints: [TEST_CLIP], grams_can_move_to: blackD }));
    await settle();

    expect(current().textContent).toContain('Black D');
    await openReview(blackD);
    await press('Move to Black D');
    expect(http.expectOne(`${REVIEWS}/review-1/answer`).request.body.decision).toBe('move');
  });

  it('no longer says why it was refused once something else is chosen', async () => {
    const drawer = await open();

    await pick(drawer, option('Black C'));
    await answerPreview();
    await press('Save change', drawer);
    saves()[0].flush(
      {
        code: 'own_print_demo_spool',
        detail: 'This is a sample spool.',
        context: {
          issues: [
            {
              code: 'own_print_demo_spool',
              kind: 'error',
              field: 'content',
              message: 'This is a sample spool.',
            },
          ],
        },
      },
      { status: 422, statusText: 'Refused' },
    );
    await settle();
    expect(drawer.textContent).toContain('This is a sample spool.');

    await pick(drawer, option('Black C'));
    expect(drawer.textContent).toContain('This is a sample spool.');

    await pick(drawer, option('Black A'));

    expect(drawer.textContent).not.toContain('This is a sample spool.');
    await press('Save change', drawer);
    expect(saves()[0].request.body).toMatchObject({ spool_id: blackA.id });
  });

  it('asks again where the spool is when the save is refused', async () => {
    const drawer = await open(3);

    await pick(drawer, option('Black C'));
    await answerPreview();
    await press('Save change', drawer);
    saves()[0].flush(
      { code: 'slot_taken', detail: 'Black C is already in slot 1.' },
      { status: 409, statusText: 'Conflict' },
    );
    await settle(300);
    await answerPreview(FROM_SLOT_1);

    expect(radio('Move Black C to')).toBeTruthy();
  });

  it('offers no spool of your own to add where sample spools go', async () => {
    rows = [row({ ...blackA, is_demo: true })];

    const drawer = await open(1, { ...SLOTS, source: 'demo' });

    await pick(drawer, (list) => {
      const search = list.querySelector('input')!;

      search.value = 'Pink';
      search.dispatchEvent(new Event('input'));
      TestBed.inject(ApplicationRef).tick();

      expect(list.textContent).toContain('No sample spool called “Pink”');
      expect(list.textContent).toContain('These are the slots of the sample printer.');
      expect(list.textContent).toContain('They take sample spools only, not your own.');
      expect(list.textContent).not.toContain('Add a spool');
      surfaces.current!.ref.close();
    });
  });

  it('keeps "already in slot 1" and the answer while "Earlier" has no time yet', async () => {
    const drawer = await open(3);

    await pick(drawer, option('Black A'));
    await answerPreview(FROM_SLOT_1);
    radio('Move Black A to').click();
    await settle();
    radio('Earlier').click();
    await settle(300);
    await answerPreview(FROM_SLOT_1);

    expect(radio('Move Black A to').checked).toBe(true);
  });

  it('shows in the field that the slot was chosen to be empty', async () => {
    const drawer = await open();

    await pick(drawer, option('Slot is empty'));

    expect(drawer.querySelector('app-spool-picker button')!.textContent).toContain('Slot is empty');
  });

  it('uses Home and End to move to the first and last choices', async () => {
    const drawer = await open();

    await pick(drawer, (list) => {
      const search = list.querySelector('input')!;
      const active = () =>
        list.querySelector('#' + search.getAttribute('aria-activedescendant'))?.textContent;
      const key = (key: string) => {
        search.dispatchEvent(new KeyboardEvent('keydown', { key, cancelable: true }));
        TestBed.inject(ApplicationRef).tick();
      };

      key('End');
      expect(active()).toContain('I don’t know what’s in it');
      key('Home');
      expect(active()).toContain('Black A');
      key('Enter');
    });

    expect(drawer.querySelector('app-spool-picker button')!.textContent).toContain('Black A');
  });

  it('does not choose "Slot is empty" for a name that no spool has', async () => {
    const drawer = await open();

    await pick(drawer, (list) => {
      const search = list.querySelector('input')!;

      search.value = 'Blakc';
      search.dispatchEvent(new Event('input'));
      search.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', cancelable: true }));
      expect(surfaces.current).not.toBeNull();
      surfaces.current!.ref.close();
    });
    await press('Save change', drawer);

    expect(saves()).toHaveLength(0);
  });

  describe('with "Earlier"', () => {
    const field = (label: string) =>
      labels()
        .find((one) => one.textContent?.trim() === label)!
        .closest('app-field-frame')!
        .querySelector('input')!;

    async function enter(label: string, value: string): Promise<void> {
      field(label).value = value;
      field(label).dispatchEvent(new Event('input'));
      await settle();
    }

    let drawer: HTMLElement;

    beforeEach(async () => {
      drawer = await open();
      await pick(drawer, option('Black C'));
      radio('Earlier').click();
      await settle();
    });

    it('sends the day and time as an instant', async () => {
      await enter('Time', '18:00');
      await press('Save change', drawer);

      expect(saves()[0].request.body).toMatchObject({ since: '2026-01-15T17:00:00.000Z' });
    });

    it('sends nothing without a time, and says so at the field', async () => {
      await press('Save change', drawer);

      expect(saves()).toHaveLength(0);
      expect(drawer.textContent).toContain('Enter the time.');
    });

    it('sends nothing without a day, and goes to that field', async () => {
      await enter('Time', '18:00');
      await enter('Day', '');
      await press('Save change', drawer);

      expect(saves()).toHaveLength(0);
      expect(document.activeElement).toBe(field('Day'));
      expect(drawer.textContent).toContain('Enter the day.');
    });

    it('refuses a time that the clock skipped', async () => {
      await enter('Day', '30-3-2025');
      await enter('Time', '02:30');
      await press('Save change', drawer);

      expect(saves()).toHaveLength(0);
      expect(drawer.textContent).toContain('the clock went forward. Choose another.');
    });
  });
});
