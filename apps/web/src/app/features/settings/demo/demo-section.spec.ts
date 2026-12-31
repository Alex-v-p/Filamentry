import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';

import { forgetKeptSaves } from '../../../core/saves/save-testing';
import { Toasts } from '../../../shared/ui/toast';
import { button, press } from '../testing';
import type { Demo } from './demo-data';
import { DemoSection } from './demo-section';
import type { Removal } from './removal-words';

function demo(changes: Partial<Demo> = {}): Demo {
  return {
    state: 'loaded',
    models_done: 13,
    models_total: 13,
    spools_total: 7,
    problem: null,
    differences: [],
    printer: 'recording',
    ...changes,
  };
}

function removal(changes: Partial<Removal> = {}): Removal {
  return {
    seen: 'list-1',
    models: 13,
    archived_models: 3,
    spools: 7,
    has_sample_plan: false,
    prints: 2,
    logged_prints: 0,
    alerts: 1,
    has_sample_hours: true,
    own_models: 2,
    own_spools: 1,
    own_prints: 0,
    has_own_hours: false,
    added: [],
    printer: 'recording',
    ...changes,
  };
}

async function openSection(now: Demo) {
  TestBed.configureTestingModule({
    providers: [
      provideHttpClient(),
      provideHttpClientTesting(),
      provideRouter([{ path: '**', children: [] }]),
    ],
  });

  const http = TestBed.inject(HttpTestingController);
  const fixture = TestBed.createComponent(DemoSection);

  http.expectOne('/api/v1/demo').flush(now);
  await fixture.whenStable();

  const text = () => document.body.textContent!.replace(/\s+/g, ' ');

  return { http, fixture, text };
}

afterEach(() => {
  forgetKeptSaves();
  document.querySelectorAll('.cdk-overlay-container').forEach((element) => element.remove());
});

describe('the demo data in the settings', () => {
  it('names what is yours before it removes anything, and sends that list back', async () => {
    const { http, text } = await openSection(demo());

    await press(button('Remove'));
    http.expectOne('/api/v1/demo/removal').flush(
      removal({
        added: [
          {
            kind: 'spool',
            name: 'White W-02',
            files: 0,
            revisions: 0,
            estimates: 0,
            tags: 0,
            links: 0,
            weighings: 2,
            has_note: false,
            has_price: false,
          },
        ],
      }),
    );

    await vi.waitFor(() => expect(text()).toContain('2 weighings of White W-02'));
    expect(button('Remove demo data')).toBeUndefined();

    await press(button('Continue'));
    expect(text()).toContain('2 models and 1 spool of your own');

    await press(button('Remove demo data'));

    const sent = http.expectOne('/api/v1/demo/removal');

    expect(sent.request.body).toEqual({ seen: 'list-1' });

    const toast = vi.spyOn(TestBed.inject(Toasts), 'success');

    sent.flush(demo({ state: 'none' }));
    await vi.waitFor(() => expect(toast).toHaveBeenCalledOnce());
    expect(TestBed.inject(Router).url).toBe('/');
  });

  it('shows the new list when something of the owner changed meanwhile', async () => {
    const { http, text } = await openSection(demo());

    await press(button('Remove'));
    http.expectOne('/api/v1/demo/removal').flush(removal());
    await vi.waitFor(() => expect(button('Remove demo data')).toBeTruthy());
    await press(button('Remove demo data'));
    http
      .expectOne('/api/v1/demo/removal')
      .flush(
        { code: 'demo_changed', detail: 'd', about_key: true },
        { status: 409, statusText: 'x' },
      );

    const again = await vi.waitFor(() => http.expectOne('/api/v1/demo/removal'));

    again.flush(removal({ seen: 'list-2', own_models: 3 }));
    await vi.waitFor(() => expect(text()).toContain('3 models'));
    expect(text()).toContain('Nothing was removed');
  });

  it('never says that nothing changed when the answer to a removal is lost', async () => {
    const { http, text } = await openSection(demo());

    await press(button('Remove'));
    http.expectOne('/api/v1/demo/removal').flush(removal());
    await vi.waitFor(() => expect(button('Remove demo data')).toBeTruthy());
    await press(button('Remove demo data'));
    http.expectOne('/api/v1/demo/removal').error(new ProgressEvent('error'));

    await vi.waitFor(() => expect(text()).toContain('may be removed already'));
    expect(button('Check again')).toBeTruthy();
  });

  it('shows how far loading is, and what is different afterwards', async () => {
    const { http, text } = await openSection(demo({ state: 'none', models_done: 0 }));

    await press(button('Load'));
    http
      .expectOne('/api/v1/demo/load')
      .flush(demo({ state: 'loading', models_done: 0, printer: 'own' }));

    const following = await vi.waitFor(() => http.expectOne('/api/v1/demo'));

    following.flush(demo({ state: 'loading', models_done: 6, printer: 'own' }));
    await vi.waitFor(() => expect(text()).toContain('Adding demo models, 6 of 13'));

    const last = await vi.waitFor(() => http.expectOne('/api/v1/demo'), { timeout: 4000 });

    last.flush(demo({ differences: ['Your hours stay.'] }));
    await vi.waitFor(() => expect(text()).toContain('Your hours stay.'));
  });

  it('says why it did not load and offers to try again', async () => {
    const { http, text } = await openSection(demo({ state: 'none', models_done: 0 }));

    await press(button('Load'));
    http
      .expectOne('/api/v1/demo/load')
      .flush(
        { code: 'disk_full', detail: 'The disk is full.', about_key: true },
        { status: 409, statusText: 'x' },
      );

    await vi.waitFor(() => expect(text()).toContain('The disk is full.'));
    expect(button('Try again')).toBeTruthy();
  });
});
