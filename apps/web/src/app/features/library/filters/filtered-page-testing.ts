/** The library page with a faked API, for the specs of filters, grams and fits. */
import { Location } from '@angular/common';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { provideLocationMocks } from '@angular/common/testing';
import { Provider, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import { PRINTER_STATUS_SOURCE } from '../../../core/shell/shell-sources';
import { PhoneForm } from '../../../shared/ui/surface';
import { DEVICE_STORAGE } from '../data/device-storage';
import { memoryStorage, model } from '../data/library-testing';
import { libraryRoutes } from '../library.routes';

const TRIES = 100;

const BETWEEN_TRIES_MS = 10;

export const onPhone: Provider = { provide: PhoneForm, useValue: { isPhone: signal(true) } };

export async function openFilteredPage(url: string, providers: Provider[] = []) {
  TestBed.configureTestingModule({
    providers: [
      provideHttpClient(),
      provideHttpClientTesting(),
      provideRouter(libraryRoutes),
      provideLocationMocks(),
      { provide: DEVICE_STORAGE, useValue: memoryStorage().storage },
      { provide: PRINTER_STATUS_SOURCE, useValue: { snapshot: () => null } },
      ...providers,
    ],
  });

  const harness = await RouterTestingHarness.create(url);
  const http = TestBed.inject(HttpTestingController);
  const router = TestBed.inject(Router);

  router.setUpLocationChangeListener();

  /** The newest request for this path that is still awaited. */
  const sent = async (path: string) => {
    for (let tried = 0; tried < TRIES; tried++) {
      harness.detectChanges();

      const newest = http
        .match((request) => request.url === path)
        .filter((request) => !request.cancelled)
        .at(-1);

      if (newest) {
        return newest;
      }

      await new Promise((resolve) => setTimeout(resolve, BETWEEN_TRIES_MS));
    }

    throw new Error(`Nothing asks for ${path}`);
  };

  const answer = async (path: string, body: object) => {
    const request = await sent(path);

    request.flush(body);
    harness.detectChanges();

    return request.request;
  };

  const fail = async (path: string) => {
    const request = await sent(path);

    request.flush({}, { status: 500, statusText: 'Server Error' });
    harness.detectChanges();
  };

  const list = (items: ReturnType<typeof model>[]) =>
    answer('/api/v1/catalogue/models', {
      items,
      total: items.length,
      limit: 24,
      offset: 0,
      search: null,
    });

  const contents = () =>
    answer('/api/v1/catalogue/contents', {
      collections: [],
      counts: { all_models: 1, archived: 0, favourites: 0, recently_opened: 0, tags: 0 },
      saved_searches: [],
    });

  /** The names of the models under one `data-section`. */
  const names = (section: string) =>
    [
      ...harness.routeNativeElement!.querySelectorAll(
        `[data-section="${section}"] [data-model-link]`,
      ),
    ].map((link) => link.textContent?.trim());

  /** Surfaces and messages live outside the page, so the whole document is searched. */
  const text = () => document.body.textContent + (harness.routeNativeElement!.textContent ?? '');

  const address = () => TestBed.inject(Location).path();

  return { harness, router, sent, answer, fail, list, contents, names, text, address };
}

export function removeOverlays(): void {
  document.querySelectorAll('.cdk-overlay-container').forEach((element) => element.remove());
}
