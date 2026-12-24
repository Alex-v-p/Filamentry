/** The filter popover without a connection: its choices come from the models on this device. */
import { TestBed } from '@angular/core/testing';

import { Connection } from '../../../core/shell/connection';
import { DEVICE_STORAGE } from '../data/device-storage';
import { memoryStorage, model } from '../data/library-testing';
import { openFilteredPage, removeOverlays } from './filtered-page-testing';

describe('the filter popover without a connection', () => {
  afterEach(() => {
    localStorage.clear();
    removeOverlays();
  });

  it('offers the choices of the models on this device', async () => {
    const kept = memoryStorage({ models: [model()], contents: null, tags: {}, savedAt: 0 });
    const page = await openFilteredPage('/', [{ provide: DEVICE_STORAGE, useValue: kept.storage }]);
    const connection = TestBed.inject(Connection);
    const request = await page.sent('/api/v1/catalogue/models');

    request.error(new ProgressEvent('error'));
    connection.missed();
    connection.missed();
    page.harness.detectChanges();

    const chip = [...page.harness.routeNativeElement!.querySelectorAll('button')].find((one) =>
      one.textContent?.trim().startsWith('Material'),
    )!;

    chip.click();

    await vi.waitFor(() => {
      page.harness.detectChanges();

      const row = document.querySelector('.cdk-overlay-container label.check');

      expect(row?.textContent).toContain('PETG');
      expect(row?.textContent).toContain('1');
    });
  });
});
