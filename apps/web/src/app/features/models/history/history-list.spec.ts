import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import type { HistoryPrint } from '../data/model-types';
import { ModelStore } from '../data/model-store';
import { HistoryList } from './history-list';

it('shows the printer history’s known minimum on the model history row', async () => {
  TestBed.configureTestingModule({
    providers: [ModelStore, provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
  });
  const store = TestBed.inject(ModelStore);
  const http = TestBed.inject(HttpTestingController);
  const fixture = TestBed.createComponent(HistoryList);
  const print = { attempt_id: 'failed-print', outcome: 'failed', grams: null } as HistoryPrint;

  store.modelId.set('enclosure');
  fixture.componentRef.setInput('modelId', 'enclosure');
  fixture.componentRef.setInput('rows', [{ print, revisions: [{ id: 'r1', label: 'a' }] }]);
  TestBed.tick();
  http
    .expectOne('/api/v1/library/models/enclosure')
    .flush({ parts: [], prints_with_unknown_contents: [] });
  await fixture.whenStable();

  const row = { print: { attempt_id: 'failed-print' }, used_g: '44', used_is_minimum: true };
  for (const request of http.match(
    ({ url }) => url === '/api/v1/printer/models/enclosure/prints',
  )) {
    request.flush({ items: [row], open: [], offset: 0, total: 1 });
  }
  await fixture.whenStable();

  expect(fixture.nativeElement.textContent).toContain('At least 44 g');
});
