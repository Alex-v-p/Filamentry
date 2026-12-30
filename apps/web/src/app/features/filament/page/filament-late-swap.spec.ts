/**
 * Windows that open while the address of a drawer is being left: the question about a late swap
 * (H33.7), and a form that is opened again over another drawer.
 */
import { Location } from '@angular/common';
import { provideHttpClient } from '@angular/common/http';
import {
  HttpTestingController,
  TestRequest,
  provideHttpClientTesting,
} from '@angular/common/http/testing';
import { Component, Provider } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, RouterOutlet } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import { PendingSaves } from '../../../core/saves/pending-saves';
import { Surfaces } from '../../../shared/ui/surface';
import { cleanUpPage, openPanes, setUpSurfaces } from '../../../shared/ui/surface/surface-testing';
import { filamentRoutes } from '../filament.routes';
import { openSlotDrawer } from '../slots/slot-drawer';
import { preview, result, spoolRef } from '../weigh/weigh-testing';
import { list } from './test-list';

@Component({ selector: 'app-host', imports: [RouterOutlet], template: '<router-outlet />' })
class Host {}

@Component({ selector: 'app-other-page', template: '' })
class OtherPage {}

const SLOTS_URL = '/api/v1/filament/slots';

const slot = (channel: number | null) => ({
  amount: null,
  channel,
  colour_note: null,
  content: 'unknown',
  in_use: false,
  is_before_running_print: false,
  since: null,
  since_unknown: false,
  slot_kind: channel === null ? 'external' : 'feeder',
  spool: null,
});

const SLOTS = {
  active_channel: null,
  active_is_fresh: false,
  active_seen_at: null,
  has_unreported_slots: false,
  holder: slot(null),
  now: '2026-01-15T17:16:00Z',
  printer_id: 'printer-1',
  slots: [slot(1), slot(2)],
  source: 'own',
};

/** The answer to a change that leaves a confirmed print on the wrong spool. */
const CHANGED = {
  changed: true,
  confirmed_prints: [
    {
      attempt_id: 'print-1',
      name: 'Test clip',
      started_at: '2026-01-15T09:00:00Z',
      grams: '6',
      settlement_number: 1,
      from_spool: spoolRef({ id: 'spool-a', label: 'Black A' }),
      channel: 1,
    },
  ],
  event_id: 'event-1',
  grams_can_move_to: spoolRef({ id: 'spool-c', label: 'Black C' }),
  left: null,
  reopened_prints: [],
  since: '2026-01-15T16:30:00Z',
  slot: { channel: 1, slot_kind: 'feeder' },
};

function answerFor({ request }: TestRequest): object | null {
  if (request.url.endsWith('/weigh-ins/preview')) {
    return preview();
  }

  if (request.url.endsWith('/preview')) {
    return { leaves: null, prints: [], spools: [], confirmed_prints_that_stay: [] };
  }

  if (request.method !== 'GET') {
    return null;
  }

  switch (request.url) {
    case '/api/v1/filament':
      return list({ items: [], total: 0 });
    case '/api/v1/filament/slot-reviews':
      return [
        {
          ...CHANGED.confirmed_prints[0],
          review_id: 'review',
          provenance: 'manual',
          from_spool_id: 'spool-a',
          to_spool_id: 'spool-c',
          to_spool: CHANGED.grams_can_move_to,
        },
      ];
    case SLOTS_URL:
      return SLOTS;
    case '/api/v1/filament/weigh/next':
      return { spool: null };
    default:
      return { items: [] };
  }
}

// Each test walks through real drawers, with their waits.
describe('a window that opens while the address of a drawer is left', { timeout: 20_000 }, () => {
  let http: HttpTestingController;

  let harness: RouterTestingHarness;

  /** The saves and look-ups, which each test answers itself. */
  let unanswered: TestRequest[];

  /** Lets the app and the browser history catch up, and answers everything that only reads. */
  async function settle(): Promise<void> {
    for (let round = 0; round < 4; round += 1) {
      await new Promise((resolve) => setTimeout(resolve, 60));
      TestBed.tick();

      for (const request of http.match(() => true).filter((one) => !one.cancelled)) {
        const answer = answerFor(request);

        if (answer) {
          request.flush(answer);
        } else {
          unanswered.push(request);
        }
      }

      harness.detectChanges();
    }
  }

  async function setUp({ phone = false } = {}): Promise<void> {
    sessionStorage.clear();
    unanswered = [];
    await setUpSurfaces({
      phone,
      routes: [
        { path: 'filament', component: Host, children: filamentRoutes },
        { path: 'other', component: OtherPage },
      ],
      providers: [provideHttpClient() as unknown as Provider, provideHttpClientTesting()],
    });
    http = TestBed.inject(HttpTestingController);
    TestBed.inject(Router).setUpLocationChangeListener();
    harness = await RouterTestingHarness.create();
  }

  async function go(url: string): Promise<void> {
    await TestBed.inject(Router).navigateByUrl(url);
    await settle();
  }

  async function goBack(): Promise<void> {
    TestBed.inject(Location).back();
    await settle();
  }

  async function press(text: string): Promise<void> {
    const controls = openPanes().at(-1)!.querySelectorAll<HTMLElement>('button, [role=option]');

    [...controls].find((one) => one.textContent?.trim().startsWith(text))!.click();
    await settle();
  }

  const held = (url: string) => unanswered.find(({ request }) => request.url.endsWith(url))!;

  const isShown = (selector: string) => document.querySelector(selector) !== null;

  const currentUrl = () => TestBed.inject(Router).url;

  /** Says in the open slot drawer that the slot is empty, and sends it. */
  async function sendEmptySlot(): Promise<TestRequest> {
    await press('Empty');
    const write = unanswered.find(({ request }) => request.method === 'PUT')!;
    expect(write.request.body.content).toBe('empty');
    return write;
  }

  async function reviewFromPage(): Promise<void> {
    expect(isShown('app-slot-reviews')).toBe(false);
    document.querySelector<HTMLElement>('app-slot-review-link button')!.click();
    await settle();
    expect(isShown('app-slot-reviews')).toBe(true);
    expect(openPanes().at(-1)!.textContent).toContain('Black C');
  }

  /** The save gets no answer and the owner closes the drawer. Returns the look-up of the save. */
  async function closeWithoutAnswer(): Promise<TestRequest> {
    const request = await sendEmptySlot();

    request.flush(null, { status: 503, statusText: 'Unavailable' });
    await settle();
    await press('Close');

    expect(openPanes()).toHaveLength(0);

    return held('/outcome');
  }

  const weightField = () => document.querySelector<HTMLInputElement>('#weigh-weight')!;

  /** Opens the drawer for Black B and types a weight, up to the answer that Save needs. */
  async function startWeighing(): Promise<void> {
    await go('/filament/weigh?spool=spool-b');
    weightField().value = '356';
    weightField().dispatchEvent(new Event('input'));
    await settle();
    await settle();
  }

  afterEach(() => {
    cleanUpPage();
    document.querySelector('.cdk-overlay-container')?.remove();
  });

  it.each([
    { from: 'the page under it', before: ['/filament'], phone: false, after: '/filament' },
    { from: 'the page under it', before: ['/filament'], phone: true, after: '/filament' },
    { from: 'a link', before: [], phone: false, after: '/filament' },
    { from: 'a link', before: [], phone: true, after: '/filament' },
    { from: 'another page', before: ['/other'], phone: false, after: '/other' },
    { from: 'another page', before: ['/other'], phone: true, after: '/other' },
  ])(
    'asks about a late swap after a drawer opened from $from (phone: $phone)',
    async ({ before, phone, after }) => {
      await setUp({ phone });

      for (const url of [...before, '/filament/slots/1']) {
        await go(url);
      }

      (await sendEmptySlot()).flush(CHANGED);
      await settle();

      expect(isShown('app-slot-drawer')).toBe(true);
      expect(isShown('app-slot-reviews')).toBe(false);
      await press('Review');
      expect(isShown('app-slot-reviews')).toBe(true);
      expect(currentUrl()).toBe(after);

      // On a wide window a dialog has no step of its own in the history.
      if (phone) {
        await goBack();

        expect(openPanes()).toHaveLength(0);
        expect(currentUrl()).toBe(after);
      }
    },
  );

  it('asks about a late swap that is only known once another drawer is open', async () => {
    await setUp();
    await go('/filament');
    await go('/filament/slots/1');
    const lookUp = await closeWithoutAnswer();

    await go('/filament/weigh');
    expect(isShown('app-weigh-drawer')).toBe(true);

    lookUp.flush({ state: 'done', result: CHANGED });
    await settle();

    expect(isShown('app-weigh-drawer')).toBe(true);
    openPanes().at(-1)!.querySelector<HTMLElement>('[aria-label="Close"]')!.click();
    await settle();
    expect(isShown('app-weigh-drawer')).toBe(false);
    await reviewFromPage();
    expect(currentUrl()).toBe('/filament');
  });

  it('asks about a late swap once a drawer that was saving has closed', async () => {
    await setUp();
    await go('/filament');
    await go('/filament/slots/1');
    const lookUp = await closeWithoutAnswer();

    await startWeighing();
    await press('Save weight');
    lookUp.flush({ state: 'done', result: CHANGED });
    await settle();

    expect(isShown('app-weigh-drawer')).toBe(true);
    expect(isShown('app-slot-reviews')).toBe(false);

    held('/weigh-ins').flush(result());
    await settle();

    expect(isShown('app-weigh-drawer')).toBe(false);
    await reviewFromPage();
    expect(currentUrl()).toBe('/filament');
  });

  it('asks about a late swap once a drawer that the owner kept has closed', async () => {
    await setUp();
    await go('/filament');
    await go('/filament/slots/1');
    const lookUp = await closeWithoutAnswer();

    await startWeighing();
    lookUp.flush({ state: 'done', result: CHANGED });
    await settle();
    expect(weightField().value).toBe('356');
    openPanes().at(-1)!.querySelector<HTMLElement>('[aria-label="Close"]')!.click();
    await settle();
    await press('Keep editing');

    expect(isShown('app-slot-reviews')).toBe(false);
    expect(weightField().value).toBe('356');

    // This drawer has no Cancel button: its cross closes it.
    openPanes().at(-1)!.querySelector<HTMLElement>('[aria-label="Close"]')!.click();
    await settle();
    await press('Discard changes');

    expect(isShown('app-weigh-drawer')).toBe(false);
    await reviewFromPage();
    expect(currentUrl()).toBe('/filament');
  });

  it.each([false, true])(
    'opens what waited for "Discard changes" of a drawer with an address (phone: %s)',
    async (phone) => {
      await setUp({ phone });
      await go('/filament');
      await go('/filament/slots/1');
      const lookUp = await closeWithoutAnswer();

      lookUp.flush({ state: 'closed' });
      await settle();
      await startWeighing();
      TestBed.inject(PendingSaves).unsaved()[0].reopen();
      await settle();

      expect(isShown('app-slot-drawer')).toBe(false);

      await press('Discard changes');

      expect(isShown('app-weigh-drawer')).toBe(false);
      expect(isShown('app-slot-drawer')).toBe(true);
      expect(currentUrl()).toBe('/filament');
    },
  );

  it('keeps a form that is opened again over another drawer', async () => {
    await setUp();
    await go('/filament');
    await go('/filament/slots/1');
    const lookUp = await closeWithoutAnswer();

    lookUp.flush({ state: 'closed' });
    await settle();
    await go('/filament/weigh');
    TestBed.inject(PendingSaves).unsaved()[0].reopen();
    await settle();

    expect(isShown('app-weigh-drawer')).toBe(false);
    expect(isShown('app-slot-drawer')).toBe(true);
    // Its values aren't saved, but nothing is lost by leaving the other drawer.
    expect(openPanes().at(-1)!.textContent).not.toContain('Discard');
    expect(currentUrl()).toBe('/filament');
  });

  it('leaves no way back to the drawer from a link that another one replaced', async () => {
    await setUp();
    // The page the owner was on before following the link; the app hasn't seen it.
    TestBed.inject(Location).go('/other');
    await go('/filament/weigh');

    openSlotDrawer(TestBed.inject(Surfaces), { slot: 1 });
    await settle();

    expect(isShown('app-slot-drawer')).toBe(true);

    await goBack();

    expect(openPanes()).toHaveLength(0);
    expect(currentUrl()).toBe('/filament');

    await goBack();

    expect(currentUrl()).toBe('/other');
  });
});
