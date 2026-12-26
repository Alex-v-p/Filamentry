import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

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
  it('gives an ended print its place, without a form', async () => {
    const element = await show(FINISHED);

    expect(element.querySelector('app-ended-print-place')).not.toBeNull();
    expect(element.querySelector('app-ended-print-place button')).toBeNull();
    expect(element.querySelector('app-ended-print-place input')).toBeNull();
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

  it('has nothing on it that operates the printer', async () => {
    const element = await show({ ...FINISHED, state: 'printing' });
    const controls = [...element.querySelectorAll('button')].map((one) => one.textContent.trim());

    expect(controls).toEqual([]);
  });

  it('copes with a printer of which nothing was stored yet', async () => {
    const element = await show({ ...PAGE, state: 'connecting' });

    expect(element.querySelector('app-camera-panel')).toBeNull();
    expect(element.querySelector('app-progress-block')).not.toBeNull();
  });

  it('shows the first use without a printer', async () => {
    const element = await show({ ...PAGE, state: 'no_printer' });

    expect(element.querySelector('app-no-printer')).not.toBeNull();
    expect(element.querySelector('app-slots-block')).toBeNull();
  });
});
