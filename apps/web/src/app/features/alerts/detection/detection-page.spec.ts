import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { forgetKeptSaves } from '../../../core/saves/save-testing';
import { DetectionPage } from './detection-page';
import type { DetectionPageView } from './detection-words';

const PAGE: DetectionPageView = {
  source: 'own',
  settings: { sensitivity: 'normal', persistence_s: 30, keep_recent_s: 1800, version: 1 },
  switches: [
    { source: 'own', is_on: false, changed_at: null, blocked_by: 'trial_needed', version: 0 },
  ],
  this_print: null,
  earlier_prints: [],
  model: {
    name: null,
    node_name: 'AI computer',
    state: 'not_configured',
    not_checking_since: null,
    changed_since_trial: false,
  },
  trial: null,
  recent_pictures: { count: 0, size_bytes: null },
  expected_sizes: {},
};

describe('the page Camera detection', () => {
  afterEach(() => forgetKeptSaves());

  it('leads to the trial instead of turning detection on without one', async () => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });

    const fixture = TestBed.createComponent(DetectionPage);
    const http = TestBed.inject(HttpTestingController);
    const element: HTMLElement = fixture.nativeElement;

    fixture.detectChanges();

    const request = await vi.waitFor(() => http.expectOne('/api/v1/ai/detection/page'));

    request.flush(PAGE);
    fixture.detectChanges();

    element.querySelector<HTMLButtonElement>('[aria-labelledby="watch-label"]')!.click();
    fixture.detectChanges();

    expect(element.textContent).toContain('Start a trial');
    expect(http.match((sent) => sent.url === '/api/v1/ai/detection/switch')).toEqual([]);
  });
});
