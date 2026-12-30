import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { fakeSaving, forgetKeptSaves } from '../../../core/saves/save-testing';
import { FORM_SURFACES } from '../../../shared/ui/forms';
import { FakeSurfaces } from '../../../shared/ui/forms/fake-surfaces';
import { Surfaces } from '../../../shared/ui/surface';
import {
  attempt,
  facts,
  effect,
  settle,
} from '../../../shared/prints/result-form/result-form-testing';
import { PAGE } from './page-testing';
import type { PrintData, PrinterData, PrinterPageData } from './page-types';
import { PrinterPage } from './printer-page';

const NOW = '2026-01-15T18:40:00Z';

const UNSUPPORTED = { state: 'unsupported' } as const;

const PRINTER = {
  id: 'printer-1',
  display_name: 'Centauri Carbon 2',
  simulated: true,
  verified_hardware: false,
  now: NOW,
  status: { state: 'fresh', value: 'finished', observed_at: NOW },
  remaining_s: UNSUPPORTED,
  nozzle_c: UNSUPPORTED,
  bed_c: UNSUPPORTED,
  channels: UNSUPPORTED,
  camera: { state: 'unsupported', received_at: null },
} as unknown as PrinterData;

const PRINT = {
  id: 'print-1',
  label: 'Test clip',
  confirmed_at: null,
  form_is_folded: false,
  contents: [],
  started_at: '2026-01-15T18:00:00Z',
  ended_by: '2026-01-15T18:30:00Z',
  ended_after: '2026-01-15T18:29:00Z',
  end_seen: true,
  plate_id: null,
} as unknown as PrintData;

const FINISHED: PrinterPageData = {
  ...PAGE,
  state: 'finished',
  printer: PRINTER,
  headline: PRINT,
};

async function show(page: PrinterPageData): Promise<HTMLElement> {
  TestBed.configureTestingModule({
    providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
  });

  const fixture = TestBed.createComponent(PrinterPage);
  const http = TestBed.inject(HttpTestingController);

  await fixture.whenStable();
  http.expectOne('/api/v1/printer/page').flush(page);
  await fixture.whenStable();

  return fixture.nativeElement as HTMLElement;
}

describe('the Printer page', () => {
  it('offers one-tap results inline for an ended print', async () => {
    const element = await show(FINISHED);

    expect(element.querySelector('app-ended-print-place')).not.toBeNull();
    const http = TestBed.inject(HttpTestingController);
    const path = '/api/v1/printer/attempts/print-1';
    http.expectOne(path).flush({ ...attempt, id: PRINT.id });
    http.expectOne(path + '/form').flush(facts({ attempt_id: PRINT.id }));
    TestBed.tick();
    const panel = element.querySelector('app-ended-print-place')!;
    expect(panel.textContent).toContain('Confirm good · ≈');
    expect(panel.textContent).toContain('Confirm failed · grams unknown');
    expect(panel.textContent).toContain('Save with result open');
    expect(panel.querySelector('input[data-grams]')).not.toBeNull();
  });

  it('has no such place for a print whose form was folded away', async () => {
    const element = await show({
      ...FINISHED,
      headline: { ...PRINT, form_is_folded: true },
      needs_you: 1,
      needs_you_print: PRINT,
    });

    expect(element.querySelector('app-ended-print-place')).toBeNull();
    expect(element.querySelector('app-still-needs-you a')?.getAttribute('href')).toBe(
      '/printer/confirm/print-1',
    );
  });

  it('labels an open allocation after confirmation as optional stock review', async () => {
    const element = await show({
      ...PAGE,
      needs_you: 1,
      needs_you_print: { ...PRINT, owner_result: 'good', confirmed_at: NOW },
    });
    const note = element.querySelector('app-still-needs-you a')!;
    expect(note.textContent).toContain('Optional stock review');
    expect(note.textContent).not.toContain('Not confirmed');
    expect(note.getAttribute('href')).toBe('/printer/confirm/print-1');
  });

  it('puts Watch again now under the paused headline while an ended print waits', async () => {
    const element = await show({
      ...PAGE,
      state: 'paused_by_owner',
      printer: { ...PRINTER, monitoring_paused: true },
      needs_you: 1,
      needs_you_print: PRINT,
    });

    expect(element.querySelector('app-progress-block')?.textContent).toContain(
      'Monitoring is paused until you turn it on',
    );
    expect(buttonNames(element)).toContain('Watch again now');
    expect(element.querySelector('app-still-needs-you a')?.getAttribute('href')).toBe(
      '/printer/confirm/print-1',
    );
  });

  it('copes with a printer of which nothing was stored yet', async () => {
    const element = await show({ ...PAGE, state: 'connecting' });

    expect(element.querySelector('app-camera-panel')).toBeNull();
    expect(element.querySelector('app-progress-block')).not.toBeNull();
  });

  it.each(['demo', 'own'] as const)('explains the slot source for %s', async (source) => {
    const element = await show({
      ...PAGE,
      printer: { ...PRINTER, simulated: source === 'demo' },
    });
    const http = TestBed.inject(HttpTestingController);

    http.expectOne('/api/v1/filament/slots').flush({
      source,
      active_is_fresh: false,
      slots: [],
      holder: { content: 'unknown' },
    });
    TestBed.tick();

    const slots = element.querySelector('app-slots-block')?.textContent;

    expect(
      slots?.includes(
        'These are the slots of the sample printer. Your own slots come back when you leave the sample printer.',
      ),
    ).toBe(source === 'demo');
  });

  it('shows the first use without a printer', async () => {
    const element = await show({ ...PAGE, state: 'no_printer' });

    expect(element.querySelector('app-no-printer')).not.toBeNull();
    expect(element.querySelector('app-slots-block')).toBeNull();
  });
});

const CAMERA = { state: 'fresh', frozen: false, has_frame: true, received_at: NOW };

const FRESH_PRINTER = {
  ...PRINTER,
  status: { state: 'fresh', value: 'printing', observed_at: NOW },
  remaining_s: { state: 'fresh', value: 1260, observed_at: NOW },
  printer_eta_at: '2026-01-15T19:01:00Z',
  nozzle_c: { state: 'fresh', value: 235, observed_at: NOW },
  bed_c: { state: 'fresh', value: 76, observed_at: NOW },
  camera: CAMERA,
} as unknown as PrinterData;

const PRINTING: PrinterPageData = {
  ...PAGE,
  state: 'printing',
  progress_pct: 24,
  printer: FRESH_PRINTER,
  headline: { ...PRINT, ended_by: null, ended_after: null },
};

/** The page after its first answer, on a clock that the test moves. */
function open(page: PrinterPageData) {
  vi.useFakeTimers({ now: Date.parse(NOW) });
  TestBed.configureTestingModule({
    providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
  });

  const element = TestBed.createComponent(PrinterPage).nativeElement as HTMLElement;
  const http = TestBed.inject(HttpTestingController);
  const requests = () => http.match('/api/v1/printer/page').filter((one) => !one.cancelled);

  TestBed.tick();
  requests().forEach((request) => request.flush(page));
  TestBed.tick();

  return {
    element,
    answerFor: async (seconds: number, reply = page) => {
      for (let second = 0; second < seconds; second += 1) {
        await vi.advanceTimersByTimeAsync(1000);
        requests().forEach((request) => request.flush(reply));
        TestBed.tick();
      }
    },
    /** Moves on in steps, so that every new question gets the same failure. */
    failFor: async (seconds: number, status: number) => {
      for (let second = 0; second < seconds; second += 1) {
        await vi.advanceTimersByTimeAsync(1000);

        for (const request of requests()) {
          if (status === 0) {
            request.error(new ProgressEvent('error'));
          } else {
            request.flush({ detail: 'broken' }, { status, statusText: 'x' });
          }
        }

        TestBed.tick();
      }
    },
  };
}

function buttonNames(element: HTMLElement): string[] {
  return [...element.querySelectorAll('button')].map(
    (one) => one.getAttribute('aria-label') ?? one.textContent.trim(),
  );
}

describe('the Printer page without fresh readings', () => {
  afterEach(() => vi.useRealTimers());

  it('ends the first wait for the simulated printer and recovers when it reports', async () => {
    const { element, answerFor } = open({
      ...PAGE,
      state: 'connecting',
      printer: {
        ...PRINTER,
        status: { state: 'unknown' },
        camera: { ...CAMERA, state: 'unknown', age_s: null, received_at: null, has_frame: false },
      },
    });

    await answerFor(29);
    expect(element.textContent).toContain('Connecting to the printer');
    expect(element.textContent).toContain('Waiting for the first picture');

    await answerFor(1);
    expect(element.textContent).toContain('The simulated printer isn’t running');
    expect(element.textContent).toContain('--profile demo');
    expect(element.textContent).not.toContain('Waiting for the first picture');

    await answerFor(5, PRINTING);
    expect(element.textContent).toContain('Done about 20:01');
    expect(element.textContent).not.toContain('The simulated printer isn’t running');
  });

  it('keeps the end of a print, and says that the status and the camera are gone', () => {
    const at = '2026-01-15T18:10:00Z';
    const { element } = open({
      ...FINISHED,
      printer: {
        ...FRESH_PRINTER,
        status: { state: 'unavailable', value: null, observed_at: at },
        nozzle_c: { state: 'unavailable', value: null, observed_at: at },
        camera: { ...CAMERA, state: 'unavailable', received_at: at },
      } as unknown as PrinterData,
      last_known: {
        received_at: at,
        progress_pct: 100,
        finish_at: null,
        nozzle_c: 176,
        bed_c: 68,
        active_channel: null,
      },
    });

    expect(element.textContent).toContain('Finished at 19:30');
    expect(element.textContent).toContain('No status for 30 min');
    expect(element.textContent).toContain('No picture for 30 min');
    expect(element.textContent).toContain('Last known at 19:10: nozzle 176 °C, bed 68 °C');
    expect(element.textContent).not.toContain('Status from');
    expect(element.textContent).not.toContain('still answers');
  });

  it('shows the last answer apart, with its time, when the app is out of reach', async () => {
    const { element, failFor } = open(PRINTING);

    expect(element.textContent).toContain('Done about 20:01');
    await failFor(6, 0);

    expect(element.querySelector('.display')?.textContent).toBe('Status unknown');
    expect(element.textContent).toContain('Last known, 19:40');
    expect(element.textContent).toContain('Printing, 24 %, done about 20:01');
    expect(element.textContent).toContain('Last known at 19:40: nozzle 235 °C, bed 76 °C');
    expect(element.querySelector('[role=progressbar]')).toBeNull();
  });

  it('stops showing readings as current when the server only answers with errors', async () => {
    const { element, failFor } = open(PRINTING);

    await failFor(10, 500);
    expect(element.querySelector('.display')?.textContent).toBe('Done about 20:01');

    await failFor(25, 500);
    expect(element.querySelector('.display')?.textContent).toBe('Status unknown');
    expect(element.textContent).toContain('Only the app is out of reach');
    expect(element.textContent).not.toContain('Status from');
  });

  it('shows the code of a failure once, and none that came after it', () => {
    const failedWith = (status: string) =>
      open({
        ...FINISHED,
        state: 'failed',
        error_code: '1234',
        printer: {
          ...FRESH_PRINTER,
          status: { state: 'fresh', value: status, observed_at: NOW },
        } as unknown as PrinterData,
      }).element.textContent;

    expect(failedWith('failed').split('1234')).toHaveLength(2);

    TestBed.resetTestingModule();
    expect(failedWith('idle')).not.toContain('1234');
  });

  it('says that AI is off for an own printer only, not for the recording', () => {
    const textFor = (simulated: boolean) => {
      const { element } = open({ ...PRINTING, printer: { ...FRESH_PRINTER, simulated } });

      TestBed.inject(HttpTestingController)
        .match('/api/v1/ai/detection')
        .forEach((request) =>
          request.flush({
            enabled: true,
            model_state: 'switched_off',
            sample: false,
            attempts: [],
          }),
        );
      TestBed.tick();

      return element.textContent;
    };

    expect(textFor(false)).toContain('Not checked, AI is off.');

    TestBed.resetTestingModule();
    expect(textFor(true)).not.toContain('AI is off');
  });

  it('hatches the meter for a code it doesn’t know, without a percentage', () => {
    const { element } = open({ ...PRINTING, state: 'state_unknown' });

    expect(element.querySelector('.meter.hatch')).not.toBeNull();
    expect(element.querySelector('app-progress-block .num')).toBeNull();
  });
});

describe('the buttons of the Printer page', () => {
  /** Everything that may stand here. None of it reaches the printer. */
  const ALLOWED = ['Full screen', 'Watch again now', 'Try now'];

  const PAUSED = {
    ...PRINTING,
    state: 'paused_by_owner' as const,
    printer: { ...FRESH_PRINTER, monitoring_paused: true },
  };

  beforeEach(() => {
    URL.createObjectURL = () => 'blob:picture';
    URL.revokeObjectURL = () => undefined;
  });

  afterEach(() => vi.useRealTimers());

  it('has nothing that operates the printer, in the states with the most buttons', () => {
    const found = new Set<string>();

    for (const page of [
      PRINTING,
      { ...PRINTING, state: 'paused' as const },
      { ...PRINTING, state: 'no_free_connection' as const },
      PAUSED,
      { ...FINISHED, printer: FRESH_PRINTER },
    ]) {
      const { element } = open(page);

      TestBed.inject(HttpTestingController)
        .match('/api/v1/printer/printers/printer-1/camera/frame')
        .forEach((request) =>
          request.flush(new Uint8Array([1]).buffer, { headers: { 'X-Received-At': NOW } }),
        );
      TestBed.tick();
      buttonNames(element).forEach((name) => found.add(name));
      TestBed.resetTestingModule();
      vi.useRealTimers();
    }

    expect([...found].sort()).toEqual([...ALLOWED].sort());
  });

  it('asks the app itself to watch again, and only while it can be reached', async () => {
    const { element, failFor } = open(PAUSED);
    const http = TestBed.inject(HttpTestingController);
    const isMonitoring = (request: { url: string }) => request.url.endsWith('/monitoring');
    const watchAgain = () =>
      [...element.querySelectorAll('button')].find((one) =>
        one.textContent.includes('Watch again now'),
      )!;

    watchAgain().click();

    const [request] = http.match(isMonitoring);

    expect(request.request.body).toEqual({ paused: false });
    request.flush({});

    await failFor(6, 0);
    expect(watchAgain().getAttribute('aria-disabled')).toBe('true');
    watchAgain().click();
    expect(http.match(isMonitoring)).toEqual([]);
  });

  it('tries a full printer once when asked', () => {
    const { element } = open({ ...PRINTING, state: 'no_free_connection' });

    [...element.querySelectorAll('button')]
      .find((one) => one.textContent.includes('Try now'))!
      .click();

    const requests = TestBed.inject(HttpTestingController).match((one) =>
      one.url.endsWith('/look-now'),
    );

    expect(requests.map((one) => one.request.method)).toEqual(['POST']);
  });
});

it('offers Done and Failed in one tap on a manual print even without a monitor', async () => {
  const element = await show({ ...PAGE, state: 'no_printer' });
  const http = TestBed.inject(HttpTestingController);
  http.expectOne('/api/v1/printer/attempts?state=running').flush({
    items: [{ ...attempt, state: 'running', origin: 'manual', started_at: NOW }],
  });
  TestBed.tick();
  http.expectOne('/api/v1/printer/attempts/print/form').flush(facts({ said: 'by_hand' }));
  TestBed.tick();
  const active = element.querySelector('app-manual-prints')!;
  expect(active.textContent).toContain('Printing since');
  expect(active.textContent).toContain('≈4 g');
  expect(active.textContent).toContain('Done');
  expect(active.textContent).toContain('Failed');

  const visibility = vi.spyOn(document, 'visibilityState', 'get');
  try {
    visibility.mockReturnValue('hidden');
    document.dispatchEvent(new Event('visibilitychange'));
    visibility.mockReturnValue('visible');
    document.dispatchEvent(new Event('visibilitychange'));
    TestBed.tick();
    http.expectOne('/api/v1/printer/attempts?state=running').flush({ items: [] });
    TestBed.tick();
    expect(active.textContent).not.toContain('Printing since');
  } finally {
    visibility.mockRestore();
  }
});

describe('the previous print on a phone', () => {
  const path = '/api/v1/printer/attempts/print-1';
  const line = { ...facts().lines[0], suggested_g: '24', estimate_g: '24' };
  const report = { ...attempt, id: PRINT.id, contents: [], usage_lines: [] };
  const shown = facts({ attempt_id: PRINT.id, lines: [line] });

  function start() {
    const saving = fakeSaving();
    TestBed.configureTestingModule({
      providers: [
        ...saving.providers,
        { provide: FORM_SURFACES, useExisting: FakeSurfaces },
        { provide: Surfaces, useExisting: FakeSurfaces },
      ],
    });
    const page = open(FINISHED);
    TestBed.inject(FakeSurfaces).isPhone.set(true);
    const http = TestBed.inject(HttpTestingController);
    http.expectOne(path).flush(report);
    http.expectOne(path + '/form').flush(shown);
    TestBed.tick();
    return { ...page, http, lookUps: saving.lookUps };
  }

  afterEach(() => {
    forgetKeptSaves();
    vi.useRealTimers();
  });

  it('keeps unsaved grams and notes on their original print through a new job', async () => {
    const { element, http, answerFor } = start();
    const grams = element.querySelector<HTMLInputElement>('[data-grams]')!;
    const note = element.querySelector<HTMLTextAreaElement>('#result-note')!;
    grams.value = '9';
    grams.dispatchEvent(new Event('input', { bubbles: true }));
    note.value = 'Check clip';
    note.dispatchEvent(new Event('input', { bubbles: true }));
    TestBed.tick();
    await answerFor(6, {
      ...PRINTING,
      printer: { ...FRESH_PRINTER, camera: PRINTER.camera },
      headline: { ...PRINT, id: 'next', ended_by: null },
    });
    expect(element.textContent).toContain('Done about 20:01');
    expect(element.querySelector('[data-grams]')).toBe(grams);
    expect(grams.value).toBe('9');
    expect(note.value).toBe('Check clip');
    element.querySelector<HTMLButtonElement>('[data-result-save]')!.click();
    await settle();
    http
      .match(path + '/confirm/preview')
      .filter((r) => !r.cancelled)
      .forEach((r) => r.flush(effect()));
    await settle();
    expect(http.expectOne(path + '/confirm').request.body).toMatchObject({
      notes: 'Check clip',
      lines: [{ grams: '9.00' }],
    });
    http.expectNone('/api/v1/printer/attempts/next/confirm');
  });

  it.each([false, true])(
    'scene 3 confirms, taps saved grams, edits once, saves and undoes in four taps (lost reply %s)',
    async (lost) => {
      const { element, http, lookUps } = start();
      const usage = {
        spool_id: 'black-a',
        channel: 1,
        grams: '24',
        provenance: 'slicer' as const,
        after_weigh_in_g: null,
      };
      const saved = {
        ...report,
        version: 4,
        owner_result: 'good',
        confirmed_at: NOW,
        usage_confirmed: true,
        settlement_complete: true,
        settlement_number: 1,
        usage_lines: [usage],
        undo_id: 'first',
      };
      let taps = 0;
      const tap = async (root: HTMLElement, selector: string) => {
        taps++;
        root.querySelector<HTMLButtonElement>(selector)!.click();
        await settle();
      };
      await tap(element, '[data-result-save]');
      http.expectOne(path + '/confirm/preview').flush(effect());
      await settle();
      const confirmation = http.expectOne(path + '/confirm');
      if (lost) {
        lookUps.answer = { state: 'done', result: { id: PRINT.id, undo_id: 'first' } };
        confirmation.error(new ProgressEvent('error'));
        await settle();
        expect(lookUps.asked).toEqual([confirmation.request.headers.get('Idempotency-Key')]);
        http.expectOne(path).flush(saved);
      } else {
        confirmation.flush(saved);
      }
      await settle();
      http.expectNone(path + '/confirm');
      expect(element.querySelector('[data-saved-grams]')!.textContent).toContain('≈24 g');
      await tap(element, '[data-saved-grams]');
      http.expectOne(path).flush(saved);
      const form = http.expectOne(path + '/form');
      form.flush({
        ...shown,
        version: 4,
        saved: {
          result: 'good',
          parts: [],
          lines: [usage],
          saved_at: NOW,
          before_the_end: false,
        },
      });
      await settle();
      const sheet = TestBed.inject(FakeSurfaces).current!.element;
      const field = sheet.querySelector<HTMLInputElement>('[data-grams]')!;
      expect(document.activeElement).toBe(field);
      field.value = '18';
      field.dispatchEvent(new Event('input', { bubbles: true }));
      await settle();
      await tap(sheet, '[data-result-save]');
      http.expectOne(path + '/confirm/preview').flush(effect());
      await settle();
      const correction = http.expectOne(path + '/confirm');
      expect(correction.request.body).toMatchObject({
        corrects: 1,
        lines: [{ grams: '18.00', provenance: 'manual' }],
      });
      correction.flush({
        ...saved,
        version: 5,
        settlement_number: 2,
        usage_lines: [{ ...usage, grams: '18', provenance: 'manual' }],
        undo_id: 'correction',
      });
      await settle();
      expect(element.querySelector('[data-saved-grams]')!.textContent).toContain('18 g');
      await tap(element, '[data-saved-undo]');
      expect(taps).toBe(4);
      const undo = http.expectOne('/api/v1/printer/undo');
      expect(undo.request.body).toEqual({ undo_id: 'correction' });
      undo.flush({ attempt_ids: [PRINT.id] });
      await settle();
      expect(element.querySelector('[data-saved-grams]')).toBeNull();
    },
  );
});
