import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router } from '@angular/router';

import { PendingSaves } from '../../../core/saves/pending-saves';
import { fakeSaving } from '../../../core/saves/save-testing';
import { cleanUpPage, setUpSurfaces, settle } from '../../../shared/ui/surface/surface-testing';
import type { ToastOptions } from '../../../shared/ui/toast/toast-types';
import { Toasts } from '../../../shared/ui/toast/toasts';
import { LibraryStore } from '../../library/data/library-store';
import { ChangeActions, LibraryChange } from './change-actions';

const PATH = '/api/v1/ai/changes/change';
const ACCEPTED: LibraryChange = {
  id: 'change',
  run_id: 'run',
  sort: 'new_collection',
  state: 'accepted',
  name: 'Cables',
  items: [],
  same_name: null,
  sample: false,
  made_at: '2026-01-15T17:00:00Z',
  ends_at: '2026-01-16T17:00:00Z',
  decided_at: '2026-01-15T17:00:01Z',
  collection: {
    type: 'link',
    kind: 'collection',
    id: 'cables',
    name: 'Cables',
    code: null,
    is_demo: false,
  },
};

@Component({ selector: 'app-change-test-page', template: '' })
class TestPage {}

describe('looking up an Undo without a reply', () => {
  afterEach(() => cleanUpPage());

  it.each([true, false])(
    'uses the stored outcome to show whether the collection stayed (%s)',
    async (kept) => {
      const saving = fakeSaving();
      const toasts = {
        success: vi.fn<(text: string, options?: ToastOptions) => void>(),
        noAnswer: vi.fn(() => 1),
        worked: vi.fn(),
      };

      TestBed.configureTestingModule({
        providers: [provideHttpClient(), provideHttpClientTesting()],
      });
      await setUpSurfaces({
        routes: [
          { path: '', component: TestPage },
          { path: 'collections/:id', component: TestPage },
        ],
        providers: [
          ...saving.providers,
          { provide: Toasts, useValue: toasts },
          { provide: LibraryStore, useValue: { refresh: vi.fn(), refreshContents: vi.fn() } },
        ],
      });

      const actions = TestBed.inject(ChangeActions);
      const api = TestBed.inject(HttpTestingController);
      const router = TestBed.inject(Router);
      actions.accepted(ACCEPTED, true, true);
      await settle();
      expect(router.url).toBe('/collections/cables');

      const undo = toasts.success.mock.calls[0]?.[1]?.action;
      expect(undo?.label).toBe('Undo');
      void undo?.run();

      const send = api.expectOne({ method: 'POST', url: `${PATH}/undo` });
      const key = send.request.headers.get('Idempotency-Key');
      send.flush(null, { status: 503, statusText: 'Service Unavailable' });
      await settle();
      expect(toasts.noAnswer).toHaveBeenCalledOnce();

      saving.lookUps.answer = { state: 'done' };
      const lookup = TestBed.inject(PendingSaves).lookUpNow();
      await settle();
      expect(saving.lookUps.asked).toContain(key);

      api.expectOne({ method: 'GET', url: PATH }).flush({
        ...ACCEPTED,
        state: 'undone',
        collection: kept ? ACCEPTED.collection : null,
      });
      await lookup;
      await settle();

      expect(toasts.success.mock.lastCall?.[0]).toBe(kept ? 'Undone. Kept Cables.' : 'Undone');
      expect(router.url).toBe(kept ? '/collections/cables' : '/');
      api.verify();
    },
  );
});
