import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { provideLocationMocks } from '@angular/common/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import { PRINTER_STATUS_SOURCE } from '../../../core/shell/shell-sources';
import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import { DEVICE_STORAGE } from '../data/device-storage';
import { memoryStorage, model } from '../data/library-testing';
import { libraryRoutes } from '../library.routes';

const favourites = ['comb', 'hook'].map((id) => model({ id, name: id, favourite: true }));

afterEach(() => {
  document.querySelectorAll('app-library-page').forEach((page) => page.remove());
  cleanUpPage();
});

describe('taking the star off a tile on Favourites', () => {
  it('moves the focus to the next tile, not to the page', async () => {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter(libraryRoutes),
        provideLocationMocks(),
        { provide: DEVICE_STORAGE, useValue: memoryStorage(null).storage },
        { provide: PRINTER_STATUS_SOURCE, useValue: () => undefined },
      ],
    });

    const harness = await RouterTestingHarness.create('/favourites');
    const http = TestBed.inject(HttpTestingController);
    const page = harness.routeNativeElement!;

    document.body.append(page);

    const list = await vi.waitFor(() => {
      const [found] = http.match((sent) => sent.url === '/api/v1/catalogue/models');

      expect(found).toBeDefined();

      return found;
    });

    list.flush({ items: favourites, total: 2, limit: 24, offset: 0, search: null });
    await settle();

    const star = page.querySelector<HTMLElement>('[aria-label="Favourite: comb"]')!;

    star.focus();
    star.click();
    await settle();

    expect(star.isConnected).toBe(false);
    expect(document.activeElement).toBe(page.querySelector('[data-model-link="hook"]'));
  });
});
