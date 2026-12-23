import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { PhonePrinterBar } from './phone-printer-bar';
import type { PrinterSnapshot } from './printer-status';
import { PRINTER_STATUS_SOURCE } from './shell-sources';

describe('PhonePrinterBar', () => {
  it('stays away while idle or without a printer', async () => {
    const snapshot = signal<PrinterSnapshot | null>(null);

    TestBed.configureTestingModule({
      providers: [provideRouter([]), { provide: PRINTER_STATUS_SOURCE, useValue: { snapshot } }],
    });

    const fixture = TestBed.createComponent(PhonePrinterBar);
    const link = () => (fixture.nativeElement as HTMLElement).querySelector('a');
    const idle: PrinterSnapshot = {
      watchingPausedUntil: null,
      lastStatusAt: new Date().toISOString(),
      hasFreeConnection: true,
      state: 'idle',
      percent: null,
      finishAt: null,
      printName: null,
      lastPrint: null,
    };

    await fixture.whenStable();

    expect(link()).toBeNull();

    snapshot.set(idle);
    await fixture.whenStable();

    expect(link()).toBeNull();

    snapshot.set({ ...idle, state: 'paused' });
    await fixture.whenStable();

    expect(link()).not.toBeNull();
  });
});
