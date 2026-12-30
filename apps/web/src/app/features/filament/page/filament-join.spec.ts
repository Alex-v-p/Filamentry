/** The Filament pages with their real drawers, dialogs, addresses and store, against a fake API. */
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

import { PrintResultForms } from '../../../shared/prints/result-form/print-result-forms';
import { PendingSaves } from '../../../core/saves/pending-saves';
import { cleanUpPage, openPanes, setUpSurfaces } from '../../../shared/ui/surface/surface-testing';
import { filamentRoutes } from '../filament.routes';
import { SpoolChanges } from '../forms/spool-changes';
import { spoolData } from '../spool/test-spool';
import { amount } from '../text/test-amounts';
import { preview, result, spoolRef } from '../weigh/weigh-testing';
import { list, row } from './test-list';

@Component({ selector: 'app-host', imports: [RouterOutlet], template: '<router-outlet />' })
class Host {}

const LIST = '/api/v1/filament';

/** Longer than the wait for a preview, and for the focus to reach a new row. */
const PAUSE_MS = 350;

const slot = (channel: number | null) => ({
  amount: null,
  channel,
  colour_note: null,
  content: 'empty',
  in_use: false,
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

// Each test walks through several real drawers, with their waits.
describe('the Filament pages joined', { timeout: 20_000 }, () => {
  let http: HttpTestingController;

  let harness: RouterTestingHarness;

  let rows: ReturnType<typeof row>[];

  let savedTare: string;
  let suggestion: ReturnType<typeof spoolRef> | null;

  /** How often the list was read. */
  let listReads: number;

  function answerFor({ request }: TestRequest): object | null {
    const { method, url } = request;

    if (method === 'POST') {
      if (url.endsWith('/weigh-ins/preview')) {
        return preview({ spool: spoolRef({ id: url.split('/').at(-3)! }) });
      }

      if (url.endsWith('/slots/preview')) {
        return { leaves: null, prints: [], spools: [], confirmed_prints_that_stay: [] };
      }

      return url.endsWith('/tare/preview')
        ? { readings: [], net_g: '182', after: amount({ net_g: '182' }) }
        : null;
    }

    if (method !== 'GET') {
      return null;
    }

    if (url === LIST) {
      listReads += 1;

      return {
        ...list({ items: rows, total: rows.length, spools_in_use: rows.length }),
        unassigned_print_ids: ['sleeve'],
      };
    }

    if (url === `${LIST}/slots`) {
      return SLOTS;
    }

    if (url.startsWith('/api/v1/filament/spools/')) {
      return spoolData().page;
    }

    if (url.startsWith('/api/v1/spools/')) {
      return {
        id: url.split('/').at(-1),
        label: 'Black A',
        simulated: false,
        saved_tare_g: savedTare,
        tare_is_guess: false,
        tare_copied_from: null,
      };
    }

    if (url === '/api/v1/filament/new-spool') {
      return { name: 'Black C', expected_code: 'B-03', empty_weight: null };
    }

    if (url === '/api/v1/filament/slot-reviews') return [];

    if (url === '/api/v1/filament/weigh/next') {
      return { spool: suggestion };
    }

    return { items: [] };
  }

  /** Lets the app catch up, and answers everything that only reads. */
  async function settle(ms = PAUSE_MS): Promise<void> {
    for (let round = 0; round < 3; round += 1) {
      await new Promise((resolve) => setTimeout(resolve, ms / 3));
      TestBed.tick();

      for (const request of http.match(() => true)) {
        if (request.cancelled) {
          continue;
        }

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

  /** The saves, which each test answers itself. */
  let unanswered: TestRequest[];
  const tapped: string[] = [];

  /** `attempt` counts the requests to this address that were held back, from 0. */
  async function save(url: string, body: object, attempt = 0): Promise<TestRequest> {
    const request = unanswered.filter((one) => one.request.url === url)[attempt];

    request.flush(body);
    await settle();

    return request;
  }

  async function go(url: string): Promise<void> {
    await TestBed.inject(Router).navigateByUrl(url);
    await settle();
  }

  const top = () => openPanes().at(-1)!;

  async function press(text: string, within: ParentNode = top()): Promise<void> {
    tapped.push(text);
    const controls = [...within.querySelectorAll<HTMLElement>('button, a, label, [role=option]')];
    const control =
      controls.find((one) => one.textContent?.trim() === text) ??
      controls.find((one) => one.textContent?.trim().startsWith(text));

    if (!control) {
      throw new Error(`No “${text}” in: ${within.textContent?.replace(/\s+/g, ' ')}`);
    }

    control.click();
    await settle();
  }

  async function type(input: HTMLInputElement, text: string): Promise<void> {
    input.value = text;
    input.dispatchEvent(new Event('input'));
    await settle();
  }

  const page = () => document.querySelector<HTMLElement>('app-filament-page')!;

  const weight = () => document.querySelector<HTMLInputElement>('#weigh-weight')!;

  async function openSlotPicker(): Promise<void> {
    await go('/filament/slots/2');
    expect(top().querySelector('input[aria-label="Find a spool or code"]')).not.toBeNull();
    await press('More');
    expect(top().querySelector('app-spool-picker button')).not.toBeNull();
  }

  /** "Add a spool called Zebra" from the picker of the open drawer, then the whole form. */
  async function addFromPicker(): Promise<void> {
    await openAddFromPicker();
    await fillInAndAdd();
  }

  async function openAddFromPicker(): Promise<void> {
    top().querySelector<HTMLElement>('app-spool-picker button')!.click();
    await settle();
    // A name that no spool has, so that the list offers to add it.
    await type(top().querySelector('input')!, 'Zebra');
    await press('Add a spool called');

    expect(openPanes()).toHaveLength(2);
  }

  /** The add is sent from the picker, gets no answer, and its drawer is closed. */
  async function addWithoutAnswer(): Promise<TestRequest> {
    await openAddFromPicker();
    await fillInAndSend();

    const request = unanswered.find((one) => one.request.url === '/api/v1/spools')!;

    request.error(new ProgressEvent('error'));
    await settle();
    await press('Close');

    return unanswered.find((one) => one.request.url.endsWith('/outcome'))!;
  }

  async function fillInAndSend(): Promise<void> {
    await press('More');
    await press('PETG');
    await press('Black');
    // Quick rule 2. Leaving the amount unknown is the default.
    await press('Add spool');
  }

  async function fillInAndAdd(): Promise<void> {
    await fillInAndSend();
    rows = [...rows, row('3', 'Black C')];
    await save('/api/v1/spools', { id: '3', label: 'Black C', code: 'B-03' });
  }

  beforeEach(async () => {
    sessionStorage.clear();
    rows = [row('1', 'Black A'), row('2', 'Black B')];
    listReads = 0;
    savedTare = '200';
    suggestion = null;
    unanswered = [];
    tapped.length = 0;
    await setUpSurfaces({
      routes: [{ path: 'filament', component: Host, children: filamentRoutes }],
      providers: [provideHttpClient() as unknown as Provider, provideHttpClientTesting()],
    });
    http = TestBed.inject(HttpTestingController);
    TestBed.inject(Router).setUpLocationChangeListener();
    harness = await RouterTestingHarness.create();
    await go('/filament');
  });

  afterEach(async () => {
    cleanUpPage();
    document.querySelector('.cdk-overlay-container')?.remove();
  });

  it('shows a single unassigned print and opens its spool in one tap', async () => {
    expect(page().textContent).toContain("1 print doesn't say which spool it used");
    const open = vi
      .spyOn(TestBed.inject(PrintResultForms), 'open')
      .mockResolvedValue({ kind: 'cancelled' });
    await press('Choose', page());
    expect(tapped).toEqual(['Choose']);
    expect(open).toHaveBeenCalledWith(
      { use: 'change', printId: 'sleeve', focus: 'spool' },
      expect.anything(),
    );
  });

  it('weighs the suggested spool in two taps and one entry', async () => {
    suggestion = spoolRef({ id: '1', label: 'Black A' });
    await press('Weigh', page());
    expect(document.activeElement).toBe(weight());
    expect(top().textContent).toContain('200 g');
    await type(weight(), '600');
    await press('Save weight');
    const saved = await save(
      `${LIST}/spools/1/weigh-ins`,
      result({ spool: suggestion, reading_net_g: '400', after: amount({ net_g: '400' }) }),
    );
    expect(saved.request.body).toMatchObject({ gross_g: '600', weight_only: true });
    expect(openPanes()).toHaveLength(0);
  });

  it('scene 7 keeps a blank save on the weight field, then counts 600 minus 200 once', async () => {
    suggestion = spoolRef({ id: '1', label: 'Black A' });
    await press('Weigh', page());
    await press('Save weight');
    const missing = 'Enter the weight on the scale.';
    expect(weight().closest('.field')?.textContent).toContain(missing);
    expect(top().querySelector('app-submit-summary')?.textContent).toContain(missing);
    expect(document.activeElement).toBe(weight());
    expect(unanswered.filter((r) => r.request.url.endsWith('/weigh-ins'))).toHaveLength(0);
    expect(top().textContent).toContain('200 g');
    await type(weight(), '600');
    await press('Save weight');
    const request = await save(
      `${LIST}/spools/1/weigh-ins`,
      result({
        spool: suggestion,
        reading_net_g: '400',
        after: amount({ net_g: '400' }),
      }),
    );
    expect(request.request.body).toMatchObject({
      gross_g: '600',
      weight_only: true,
      use_for_print: false,
    });
    expect(tapped).toEqual(['Weigh', 'Save weight', 'Save weight']);
    expect(unanswered.filter((r) => r.request.url.endsWith('/weigh-ins'))).toHaveLength(1);
    expect(unanswered.some((r) => /\/(apply|confirm)$/.test(r.request.url))).toBe(false);
  });

  it('scene 8 adds an unknown spool in two taps and offers its committed label and Undo', async () => {
    await press('Add a spool', page());
    await press('Add spool');
    rows = [...rows, row('3', 'U-09')];
    const request = await save('/api/v1/spools', {
      id: '3',
      code: 'U-09',
      label: 'U-09',
      event_id: 'add-event',
    });

    expect(tapped).toEqual(['Add a spool', 'Add spool']);
    expect(unanswered.filter((r) => r.request.url === '/api/v1/spools')).toHaveLength(1);
    expect(request.request.body).toMatchObject({
      label: null,
      reading: null,
      material: null,
      colour_name: null,
      bought_net_g: null,
    });
    expect(page().textContent).toContain('U-09');
    expect(page().textContent).toContain('Print a label');
    expect(document.body.textContent).toContain('Undo');
  });

  it('keeps the weigh drawer under "Add a spool" and chooses the new spool there', async () => {
    await go('/filament/weigh?spool=1');
    await type(weight(), '356');

    await addFromPicker();

    expect(openPanes()).toHaveLength(1);
    expect(weight().value).toBe('');
    await press('Use 356 g for the new spool');
    expect(weight().value).toBe('356');
    expect(top().querySelector('app-spool-picker')!.textContent).toContain('Black C');
  });

  it('keeps the slot drawer under "Add a spool" and saves the new spool in it', async () => {
    await openSlotPicker();

    await addFromPicker();
    await press('Save change');

    const request = unanswered.find((one) => one.request.url === `${LIST}/slots`)!;

    expect(request.request.body).toMatchObject({ channel: 2, spool_id: '3' });
  });

  it('hands the spool to the weigh drawer when the add is opened again from a message', async () => {
    await go('/filament/weigh?spool=1');
    await type(weight(), '356');
    const lookUp = await addWithoutAnswer();

    lookUp.flush({ state: 'closed' });
    await settle();
    TestBed.inject(PendingSaves).unsaved()[0].reopen();
    await settle();

    expect(openPanes()).toHaveLength(2);

    await press('Add spool');
    rows = [...rows, row('3', 'Black C')];
    await save('/api/v1/spools', { id: '3', label: 'Black C', code: 'B-03' }, 1);

    expect(openPanes()).toHaveLength(1);
    expect(weight().value).toBe('');
    await press('Use 356 g for the new spool');
    expect(weight().value).toBe('356');
    expect(top().querySelector('app-spool-picker')!.textContent).toContain('Black C');
  });

  it('keeps the spool of an earlier add out of a drawer that asked for another', async () => {
    await go('/filament/weigh?spool=1');
    const lookUp = await addWithoutAnswer();

    await openSlotPicker();
    await openAddFromPicker();
    rows = [...rows, row('3', 'Black C')];
    lookUp.flush({ state: 'done', result: { id: '3', label: 'Black C', code: 'B-03' } });
    await settle();

    expect(openPanes()).toHaveLength(1);
    expect(top().querySelector('app-spool-picker')!.textContent).not.toContain('Black C');
  });

  it('shows an empty weight that was saved while the weigh drawer was open', async () => {
    await go('/filament/weigh?spool=1');

    savedTare = '210';
    TestBed.inject(SpoolChanges).changed();
    await settle();

    expect(top().textContent).toContain('210 g');
  });

  it('keeps what was typed under the empty weight dialog', async () => {
    await go('/filament/weigh?spool=1');
    await type(weight(), '356');

    await press('Change');
    expect(openPanes()).toHaveLength(2);
    await type(top().querySelector('input')!, '210');
    await press('Change to 210 g');
    await save('/api/v1/spools/1/tare', {
      previous_tare_g: '200',
      tare_g: '210',
      readings: [],
      net_g: '146',
    });

    expect(openPanes()).toHaveLength(1);
    expect(weight().value).toBe('356');
  });

  it('puts the focus on the row of a spool that was added from the page', async () => {
    await go('/filament/add');

    await fillInAndAdd();
    await settle();

    expect(document.activeElement?.getAttribute('data-spool')).toBe('3');
  });

  it('reads the list again after a weighing', async () => {
    await go('/filament/weigh?spool=1');
    await type(weight(), '356');
    await press('Save weight');
    const readsBefore = listReads;

    await save(`${LIST}/spools/1/weigh-ins`, result({ spool: spoolRef({ id: '1' }) }));

    expect(listReads).toBeGreaterThan(readsBefore);
    expect(openPanes()).toHaveLength(0);
  });

  it('reads the list again after a slot was changed', async () => {
    await openSlotPicker();
    top().querySelector<HTMLElement>('app-spool-picker button')!.click();
    await settle();
    await press('Slot is empty');
    await press('Save change');
    const readsBefore = listReads;

    const change = await save(`${LIST}/slots`, {
      changed: true,
      confirmed_prints: [],
      event_id: 'event-1',
      left: null,
      reopened_prints: [],
      since: SLOTS.now,
      slot: { slot_kind: 'feeder', channel: 2 },
    });

    expect(change.request.body).toMatchObject({ channel: 2, content: 'empty' });
    expect(listReads).toBeGreaterThan(readsBefore);
  });

  it('shows the list without the spools that were marked as used up', async () => {
    await press('Select', page());
    page().querySelector<HTMLInputElement>('tbody input[type=checkbox]')!.click();
    await settle();
    await press('Mark as used up', page());

    rows = [row('2', 'Black B')];
    await save(`${LIST}/used-up`, {
      event_id: 'event-1',
      spools: [{ spool: spoolRef({ id: '1', label: 'Black A' }), net_g: '192', left: null }],
    });

    expect(page().querySelectorAll('[data-spool]')).toHaveLength(1);
  });
});
