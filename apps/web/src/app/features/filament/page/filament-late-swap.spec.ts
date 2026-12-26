/** The question about a late swap (H33.7) opens while the drawer's address is being left. */
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, RouterOutlet, provideRouter, withComponentInputBinding } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import { fakeSaving, forgetKeptSaves } from '../../../core/saves/save-testing';
import { PageChrome } from '../../../core/shell/page-chrome';
import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import { filamentRoutes } from '../filament.routes';
import { spoolRef } from '../weigh/weigh-testing';

@Component({ selector: 'app-host', imports: [RouterOutlet], template: '<router-outlet />' })
class Host {}

const SLOTS_URL = '/api/v1/filament/slots';

describe('the late swap question', () => {
  let http: HttpTestingController;

  async function wait(): Promise<void> {
    await new Promise((resolve) => setTimeout(resolve, 20));
    await settle();
  }

  beforeEach(async () => {
    TestBed.configureTestingModule({
      providers: [
        provideRouter(
          [{ path: 'filament', component: Host, children: filamentRoutes }],
          withComponentInputBinding(),
        ),
        provideHttpClient(),
        provideHttpClientTesting(),
        ...fakeSaving().providers,
      ],
    });
    http = TestBed.inject(HttpTestingController);
    TestBed.inject(PageChrome);
    TestBed.inject(Router).setUpLocationChangeListener();
    await RouterTestingHarness.create();
  });

  afterEach(async () => {
    await TestBed.inject(Router).navigateByUrl('/filament');
    await wait();
    forgetKeptSaves();
    cleanUpPage();
  });

  const click = async (selector: string, text = '') => {
    [...document.querySelectorAll<HTMLElement>(selector)]
      .find((element) => element.textContent?.includes(text))!
      .click();
    await wait();
  };

  it('stays open when the address has gone back from the slot drawer', async () => {
    await TestBed.inject(Router).navigateByUrl('/filament');
    await wait();
    await TestBed.inject(Router).navigateByUrl('/filament/slots/1');
    await wait();

    const slot = { channel: 1, slot_kind: 'feeder' };
    const place = {
      amount: null,
      colour_note: null,
      content: 'empty',
      in_use: false,
      is_before_running_print: false,
      since: null,
      since_unknown: false,
      spool: null,
    };

    http
      .match((request) => request.method === 'GET' && request.url === SLOTS_URL)
      .forEach((request) =>
        request.flush({
          active_channel: null,
          active_is_fresh: false,
          active_seen_at: null,
          has_unreported_slots: false,
          holder: { ...place, channel: null, slot_kind: 'external' },
          now: '2026-01-15T17:16:00Z',
          printer_id: 'printer-1',
          slots: [{ ...place, ...slot }],
          source: 'own',
        }),
      );
    await wait();

    const listRequests = () =>
      http.match((request) => request.method === 'GET' && request.url === '/api/v1/filament');

    // The page's own list stays unanswered; only the picker's is needed.
    listRequests();
    await click('app-spool-picker button');
    listRequests()
      .filter((request) => !request.cancelled)
      .forEach((request) => request.flush({ items: [], total: 0 }));
    await wait();
    await click('[role=option]', 'Slot is empty');
    await click('button', 'Save change');

    http
      .expectOne((request) => request.method === 'PUT' && request.url === SLOTS_URL)
      .flush({
        changed: true,
        confirmed_prints: [
          {
            attempt_id: 'print-1',
            name: 'Test clip',
            started_at: '2026-01-15T09:00:00Z',
            grams: '6',
            settlement_number: 1,
            from_spool: spoolRef({ id: 'spool-a', label: 'Black A' }),
          },
        ],
        event_id: 'event-1',
        grams_can_move_to: spoolRef({ id: 'spool-c', label: 'Black C' }),
        left: null,
        reopened_prints: [],
        since: '2026-01-15T16:30:00Z',
        slot,
      });

    for (let round = 0; round < 5; round += 1) {
      await wait();
    }

    expect(TestBed.inject(Router).url).toBe('/filament');
    expect(document.querySelector('app-late-swap-dialog')).not.toBeNull();
  });
});
