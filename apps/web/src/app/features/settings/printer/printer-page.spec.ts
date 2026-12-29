import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ApplicationRef, Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import { forgetKeptSaves } from '../../../core/saves/save-testing';
import { button, press } from '../testing';
import { PrinterPage } from './printer-page';

const NOW = '2026-01-15T17:00:00Z';

@Component({ template: '' })
class OtherPage {}

interface Slot {
  slot_kind: string;
  channel: number | null;
  content: string;
}

const UNKNOWN_SLOTS = [1, 2, 3, 4].map((channel) => feeder(channel, 'unknown'));

function feeder(channel: number, content: string): Slot {
  return { slot_kind: 'feeder', channel, content };
}

async function openPage(
  isPaused: boolean,
  slots: Slot[] = UNKNOWN_SLOTS,
  source: 'demo' | 'cc2' = 'cc2',
) {
  TestBed.configureTestingModule({
    providers: [
      provideHttpClient(),
      provideHttpClientTesting(),
      provideRouter([
        { path: 'settings/printer', component: PrinterPage },
        { path: 'other', component: OtherPage },
      ]),
    ],
  });

  const http = TestBed.inject(HttpTestingController);
  const app = TestBed.inject(ApplicationRef);
  const harness = await RouterTestingHarness.create();

  await harness.navigateByUrl('/settings/printer');
  const answerPage = async () => {
    http.expectOne('/api/v1/printer/demo-state').flush({ printer_source: source });
    http.expectOne('/api/v1/printer/page').flush({
      watching_paused_until: isPaused ? '2026-01-15T18:00:00Z' : null,
      printer: {
        id: 'printer-1',
        now: NOW,
        monitoring_paused: isPaused,
        camera: { has_frame: false, state: 'unknown', received_at: null },
        status: { state: 'live', observed_at: NOW, value: 'idle' },
        channels: { state: 'unknown', observed_at: null, value: null },
      },
    });
    http.expectOne('/api/v1/filament/slots').flush({
      slots,
      source: source === 'demo' ? 'demo' : 'own',
    });
    await app.whenStable();
  };
  await answerPage();

  const monitoring = () => http.expectOne('/api/v1/printer/printers/printer-1/monitoring');

  return { http, monitoring, harness, answerPage };
}

afterEach(() => {
  forgetKeptSaves();
  document.querySelectorAll('.cdk-overlay-container').forEach((element) => element.remove());
});

describe('monitoring in the printer settings', () => {
  it('pauses for one hour, after the question', async () => {
    const { http, monitoring } = await openPage(false);
    const pause = button('Pause monitoring');

    await press(pause);
    expect(pause?.getAttribute('aria-busy')).toBeNull();
    http.expectNone('/api/v1/printer/printers/printer-1/monitoring');
    await press(button('Keep watching'));
    http.expectNone('/api/v1/printer/printers/printer-1/monitoring');

    await press(button('Pause monitoring'));
    await press(document.querySelector<HTMLElement>('app-ask-dialog button.pri')!);

    expect((await vi.waitFor(monitoring)).request.body).toEqual({ paused: true, length: 'hour' });
  });

  it('goes on again without a question', async () => {
    const { monitoring } = await openPage(true);

    await press(button('Watch again now'));

    expect(monitoring().request.body).toEqual({ paused: false });
  });

  it('checks the original unanswered pause on return without sending another pause', async () => {
    const { http, monitoring, harness, answerPage } = await openPage(false);
    await press(button('Pause monitoring'));
    await press(document.querySelector<HTMLElement>('app-ask-dialog button.pri')!);
    const sent = await vi.waitFor(monitoring);
    const key = sent.request.headers.get('Idempotency-Key');
    const outcome = `/api/v1/system/saves/${key}/outcome`;
    sent.error(new ProgressEvent('error'));
    const lookup = await vi.waitFor(() => http.expectOne(outcome));
    lookup.flush({ state: 'working' });

    await harness.navigateByUrl('/other');
    await harness.navigateByUrl('/settings/printer');
    await answerPage();

    expect(document.querySelector('app-submit-summary')?.textContent).toContain('Check again');
    await press(button('Check again'));
    const checked = await vi.waitFor(() => http.expectOne(outcome));
    checked.flush({ state: 'working' });
    http.expectNone('/api/v1/printer/printers/printer-1/monitoring');
  });

  it('explains a monitoring refusal beside Watch again and can retry there', async () => {
    const { monitoring } = await openPage(true);

    await press(button('Watch again now'));
    monitoring().flush(
      { code: 'unavailable', detail: 'The monitoring settings are unavailable.' },
      { status: 422, statusText: 'Unprocessable Entity' },
    );

    await vi.waitFor(() =>
      expect(document.querySelector('app-submit-summary')?.textContent).toContain(
        'The monitoring settings are unavailable.',
      ),
    );
    await press(button('Try again'));
    expect(monitoring().request.body).toEqual({ paused: false });
  });
});

describe('the printer settings without a printer', () => {
  it('say where the printer is set', async () => {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([{ path: 'settings/printer', component: PrinterPage }]),
      ],
    });

    const http = TestBed.inject(HttpTestingController);
    const harness = await RouterTestingHarness.create();

    await harness.navigateByUrl('/settings/printer');
    http.expectOne('/api/v1/printer/demo-state').flush({ printer_source: 'none' });
    http.expectOne('/api/v1/printer/page').flush({ watching_paused_until: null, printer: null });
    http.expectOne('/api/v1/filament/slots').flush({ slots: UNKNOWN_SLOTS });
    await TestBed.inject(ApplicationRef).whenStable();

    const page = harness.routeNativeElement!;

    expect(page.textContent).toContain('set in the server’s .env file');
    expect(page.querySelector('a[href="/guide#printer"]')).not.toBeNull();
  });
});

describe('the slots in the printer settings', () => {
  const shown = () => document.body.textContent!.replace(/\s+/g, ' ');

  it.each(['demo', 'cc2'] as const)('explains whose slots are shown for %s', async (source) => {
    await openPage(false, UNKNOWN_SLOTS, source);

    expect(shown().includes('Your own slots are kept')).toBe(source === 'demo');
  });

  it('counts what the owner set, also before the printer reported its slots', async () => {
    await openPage(false, [
      feeder(1, 'spool'),
      feeder(2, 'spool'),
      feeder(3, 'empty'),
      feeder(4, 'unknown'),
      // A spool that is somewhere in the printer is in none of the slots.
      { slot_kind: 'unknown', channel: null, content: 'spool' },
    ]);

    expect(shown()).toContain('2 set, 1 empty, 1 unknown');
  });

  it('says that all four are unknown when none was set', async () => {
    await openPage(false);

    expect(shown()).toContain('4 unknown');
    expect(shown()).not.toContain('empty');
  });
});
