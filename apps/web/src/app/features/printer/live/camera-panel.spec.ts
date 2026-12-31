import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { cleanUpPage, find, setUpSurfaces } from '../../../shared/ui/surface/surface-testing';
import { CameraPanel } from './camera-panel';
import type { PrinterData } from './page-types';

/** The recording has a clock of its own, months away from this device's. */
const RECORDING_MS = Date.parse('2026-01-15T17:16:00Z');

const PRINTER = {
  id: 'p1',
  monitoring_paused: false,
  camera: { state: 'fresh', frozen: false, received_at: null },
} as unknown as PrinterData;

async function setup(printer = PRINTER) {
  TestBed.configureTestingModule({ providers: [provideHttpClient(), provideHttpClientTesting()] });
  await setUpSurfaces();
  vi.useFakeTimers({ now: Date.parse('2026-04-01T10:00:00Z') });
  URL.createObjectURL = () => 'blob:picture';
  URL.revokeObjectURL = () => undefined;

  const startedAt = Date.now();
  const fixture = TestBed.createComponent(CameraPanel);
  const set = (name: string, value: unknown) => fixture.componentRef.setInput(name, value);

  set('printer', printer);
  set('state', 'printing');
  set('isStatusLost', false);
  set('nowMs', RECORDING_MS);
  document.body.append(fixture.nativeElement as HTMLElement);
  TestBed.tick();

  if (!printer.monitoring_paused) {
    TestBed.inject(HttpTestingController)
      .expectOne('/api/v1/printer/printers/p1/camera/frame')
      .flush(new Uint8Array([1]).buffer, {
        headers: { 'X-Received-At': new Date(RECORDING_MS).toISOString() },
      });
    TestBed.tick();
  }

  return {
    set,
    element: fixture.nativeElement as HTMLElement,
    wait: async (ms: number) => {
      await vi.advanceTimersByTimeAsync(ms);
      set('nowMs', RECORDING_MS + Date.now() - startedAt);
      TestBed.tick();
      await vi.advanceTimersByTimeAsync(0);
      TestBed.tick();
    },
  };
}

describe('the camera picture', () => {
  afterEach(() => {
    vi.useRealTimers();
    cleanUpPage();
  });

  it('shows a short neutral placeholder with the last picture time while paused', async () => {
    const { element, set, wait } = await setup();

    expect(element.querySelector('figure img')?.classList).toContain('object-contain');
    set('printer', {
      ...PRINTER,
      monitoring_paused: true,
      camera: { ...PRINTER.camera, received_at: new Date(RECORDING_MS).toISOString() },
    });
    await wait(0);

    const placeholder = element.querySelector('.tile')!;
    expect(placeholder.querySelector('img')).toBeNull();
    expect(placeholder.className).toBe('tile col g8 items-center p-4 text-center');
    expect(placeholder.textContent).toContain('Not watching');
    expect(placeholder.textContent).toContain('Last picture 18:16');
  });

  it('keeps the last picture time unknown when there has been no picture', async () => {
    const { element } = await setup({ ...PRINTER, monitoring_paused: true });

    expect(element.querySelector('.tile')?.textContent).toContain('Last picture Unknown');
  });

  it('is grey and named "not live" once it is old, also on the full screen', async () => {
    const { element, wait } = await setup();

    expect(element.querySelector('figcaption')?.textContent).toContain('Picture from');

    element.querySelector('button')!.click();
    await wait(0);
    expect(find('app-picture-dialog figcaption').textContent).toContain('Picture from');
    expect(find('app-picture-dialog img').classList).not.toContain('grayscale');

    await wait(600_000);

    for (const place of ['app-picture-dialog', 'figure.tile']) {
      expect(find(`${place} figcaption`).textContent).toContain('Last picture 18:16, not live');
      expect(find(`${place} img`).classList).toContain('grayscale');
    }
  });

  it('says that the printer still answers only when it does', async () => {
    const { element, set, wait } = await setup();

    await wait(600_000);
    expect(element.textContent).toContain('The printer itself still answers');

    // An ended print keeps its headline when the printer goes off.
    set('state', 'finished');
    set('isStatusLost', true);
    await wait(0);
    expect(element.textContent).not.toContain('still answers');
  });
});
