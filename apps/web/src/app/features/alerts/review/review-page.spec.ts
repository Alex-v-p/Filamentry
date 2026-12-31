import { InteractivityChecker } from '@angular/cdk/a11y';
import { BreakpointObserver } from '@angular/cdk/layout';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Location } from '@angular/common';
import { provideLocationMocks } from '@angular/common/testing';
import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter, withComponentInputBinding } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';
import { of } from 'rxjs';

import { forgetKeptSaves } from '../../../core/saves/save-testing';
import { find, openPanes, settle } from '../../../shared/ui/surface/surface-testing';
import type { InboxDetail } from '../data/alert-types';
import { ReviewPage } from './review-page';

const picture = (id: string) => ({
  id,
  taken_at: '2026-01-15T17:31:00Z',
  score: null,
  is_after_alert: false,
  origin: 'own_printer',
  gone_at: null,
  gone_why: null,
});

const alert = (isDemo: boolean) =>
  ({
    id: 'strands',
    title: 'Possible loose strands',
    text: 'Two-tone label',
    category: 'visual_failure',
    started_at: '2026-01-15T17:31:00Z',
    is_demo: isDemo,
    subjects: [],
    pictures: [picture('first'), picture('second')],
    pictures_in_trial: 0,
    print_of_alert: null,
    printer: null,
    answer: null,
    has_coverage: false,
    seen_in: 2,
    found_by: null,
    result_noted: null,
    pictures_kept_until: null,
    problem: 'loose_strands',
    action: 'review',
  }) as unknown as InboxDetail;

@Component({ template: 'Inbox' })
class Inbox {}

describe('the review of an alert', () => {
  afterEach(() => forgetKeptSaves());

  async function open(url: string, detail: InboxDetail) {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([{ path: 'alerts/:id', component: ReviewPage }], withComponentInputBinding()),
        provideLocationMocks(),
      ],
    });

    const harness = await RouterTestingHarness.create(url);
    const http = TestBed.inject(HttpTestingController);

    TestBed.inject(Router).setUpLocationChangeListener();

    const request = await vi.waitFor(() => http.expectOne('/api/v1/inbox/strands'));

    request.flush(detail);
    harness.detectChanges();
    await harness.fixture.whenStable();

    const button = () =>
      [...harness.routeNativeElement!.querySelectorAll('button')].find((one) =>
        one.textContent!.includes('Add the pictures to my trial'),
      )!;

    return { harness, http, button };
  }

  it('never adds demo pictures to a trial', async () => {
    const { button, http } = await open('/alerts/strands', alert(true));

    button().click();

    expect(http.match('/api/v1/ai/trial')).toEqual([]);
  });

  it('adds the pictures of an own alert to the own trial', async () => {
    const { button, http } = await open('/alerts/strands', alert(false));

    button().click();

    const trial = await vi.waitFor(() => http.expectOne('/api/v1/ai/trial'));

    trial.flush({
      with_result: null,
      new: { id: 'trial', kind: 'own', change_blocked_by: null },
      sample_pictures: 0,
      has_saved_pictures: false,
    });

    const added = await vi.waitFor(() =>
      http.expectOne('/api/v1/ai/trial/trial/pictures/from-alert'),
    );

    expect(added.request.body).toEqual({ alert_id: 'strands' });
  });

  it('opens the picture of the address large and keeps it in the address', async () => {
    const { harness } = await open('/alerts/strands?picture=second', alert(false));

    await vi.waitFor(() => expect(document.body.textContent).toContain('Picture 2 of 2'));
    harness.detectChanges();

    expect(TestBed.inject(Router).url).toContain('picture=second');
  });

  it('goes back to the inbox after paging through the large pictures on a phone', async () => {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter(
          [
            { path: 'alerts', component: Inbox },
            { path: 'alerts/:id', component: ReviewPage },
          ],
          withComponentInputBinding(),
        ),
        provideLocationMocks(),
        {
          provide: BreakpointObserver,
          useValue: { observe: () => of({ matches: true, breakpoints: {} }) },
        },
      ],
    });
    TestBed.inject(InteractivityChecker).isVisible = () => true;

    const harness = await RouterTestingHarness.create('/alerts');
    const router = TestBed.inject(Router);
    const location = TestBed.inject(Location);

    router.setUpLocationChangeListener();
    await router.navigateByUrl('/alerts/strands');

    const http = TestBed.inject(HttpTestingController);
    const request = await vi.waitFor(() => http.expectOne('/api/v1/inbox/strands'));

    request.flush({
      ...alert(false),
      pictures: ['a', 'b', 'c', 'd', 'e'].map(picture),
    });
    harness.detectChanges();
    await settle();

    const press = async (text: string) => {
      const buttons = [...document.querySelectorAll<HTMLElement>('.cdk-overlay-pane button')];

      buttons.find((one) => one.textContent!.trim() === text)!.click();
      await settle();
    };

    find('[aria-label$="show large"]').click();
    await settle();

    for (let times = 0; times < 4; times += 1) {
      await press('Next');
    }

    expect(router.url).toBe('/alerts/strands?picture=e');

    await press('Close');
    await settle();
    location.back();
    await settle();
    await settle();

    expect(router.url).toBe('/alerts');
    expect(openPanes()).toHaveLength(0);
  });
});
