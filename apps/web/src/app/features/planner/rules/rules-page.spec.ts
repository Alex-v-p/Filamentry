import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';

import { FORM_SURFACES } from '../../../shared/ui/forms';
import { Surfaces, UnsavedChanges } from '../../../shared/ui/surface';

import { settingsView } from '../../settings/testing';
import { RulesPage } from './rules-page';

const FRAME = { plate_id: 'frame', name: 'Frame', duration_s: 74_400, overnight: 'always' };

const editView = (plates: unknown[] = []) => ({
  projects: [{ project_id: 'project', plates }],
});

const NO_PREVIEW = {
  took_too_long: false,
  no_plan: null,
  headline: null,
  totals: null,
  totals_before: null,
  too_long_for_a_day: [],
  longest_between_nights_s: 56_700,
};

describe('RulesPage', () => {
  let fixture: ComponentFixture<RulesPage> | undefined;
  let http: HttpTestingController;

  beforeEach(async () => {
    vi.useFakeTimers();

    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([]),
        { provide: FORM_SURFACES, useExisting: Surfaces },
      ],
    });

    http = TestBed.inject(HttpTestingController);
    await open();
  });

  async function open(view = settingsView(), plates: unknown[] = []): Promise<void> {
    fixture?.destroy();
    fixture = TestBed.createComponent(RulesPage);
    fixture.detectChanges();
    http.expectOne('/api/v1/planner/settings').flush(view);
    http.match('/api/v1/planner/edit').forEach((request) => request.flush(editView(plates)));
    await settle();
  }

  afterEach(() => {
    fixture?.destroy();
    fixture = undefined;
    vi.useRealTimers();
  });

  async function settle(): Promise<void> {
    await vi.advanceTimersByTimeAsync(600);
    fixture!.detectChanges();
  }

  const element = () => fixture!.nativeElement as HTMLElement;

  const nightSwitch = () =>
    [...element().querySelectorAll<HTMLButtonElement>('[role="switch"]')].find((one) =>
      element()
        .querySelector(`[id="${one.getAttribute('aria-labelledby')}"]`)
        ?.textContent!.includes('Prints may run overnight'),
    )!;

  it('shows the effect of a change before anything is saved', async () => {
    http.expectNone('/api/v1/planner/previews');

    nightSwitch().click();
    await settle();

    const request = http.expectOne('/api/v1/planner/previews');

    expect(request.request.body.change.settings.prints_may_run_overnight).toBe(false);
    http.expectNone((sent) => sent.method === 'PUT');
  });

  const press = async (words: string) => {
    [...element().querySelectorAll('button')]
      .find((one) => one.textContent!.trim() === words)!
      .click();
    await settle();
  };

  it('clears the last swap hours in two taps, keeping unspecified days and the queue', async () => {
    element().querySelector<HTMLButtonElement>('[aria-label="Remove these hours"]')!.click();
    await settle();
    await press('Save rules');

    const save = http.expectOne((request) => request.method === 'PUT');
    expect(save.request.body).toMatchObject({ weekday_hours: [], weekend_hours: null, version: 4 });
    save.flush({ ...settingsView({ weekday_hours: [], version: 5 }), event_id: 'changed' });
    await settle();
    http.expectNone('/api/v1/planner/calculations');
    expect(element().textContent).toContain('Your queue works without hours.');
  });

  const switchOf = (name: string) =>
    [...element().querySelectorAll<HTMLButtonElement>('[role="switch"]')].find((one) =>
      element()
        .querySelector(`[id="${one.getAttribute('aria-labelledby')}"]`)
        ?.textContent!.includes(name),
    )!;

  const offOvernight = () => settingsView({ prints_may_run_overnight: false });

  it('names a plate that is too long when it opens with overnight off', async () => {
    await open(offOvernight(), [{ ...FRAME, overnight: 'as_rules' }]);

    http.expectOne('/api/v1/planner/previews').flush({
      ...NO_PREVIEW,
      too_long_for_a_day: [{ plate_id: 'frame', project_id: 'project', name: 'Frame' }],
    });
    await settle();

    expect(switchOf('Frame may print at night').getAttribute('aria-checked')).toBe('false');
    expect(element().textContent).not.toContain('With these changes');
  });

  it('shows a saved exception and takes it off the plate before the rules', async () => {
    await open(offOvernight(), [FRAME]);
    http.match('/api/v1/planner/previews');

    expect(switchOf('Frame may print at night').getAttribute('aria-checked')).toBe('true');

    switchOf('Frame may print at night').click();
    await settle();
    await press('Save and see the new plan');

    http.expectNone((sent) => sent.method === 'PUT');

    const patch = http.expectOne('/api/v1/planner/draft');

    expect(patch.request.body.changes).toEqual([
      { kind: 'overnight', project_id: 'project', plate_id: 'frame', overnight: 'as_rules' },
    ]);

    patch.flush({});
    await settle();
    http.expectOne((sent) => sent.method === 'PUT');
  });

  it('doesn’t say the rules are saved when the exception got no answer', async () => {
    await open(offOvernight(), [{ ...FRAME, overnight: 'as_rules' }]);
    http.expectOne('/api/v1/planner/previews').flush({
      ...NO_PREVIEW,
      too_long_for_a_day: [{ plate_id: 'frame', project_id: 'project', name: 'Frame' }],
    });
    await settle();
    switchOf('Frame may print at night').click();
    await settle();
    await press('Save and see the new plan');

    http.expectOne('/api/v1/planner/draft').error(new ProgressEvent('error'));
    await settle();

    http.expectNone((sent) => sent.method === 'PUT');
    http.expectNone('/api/v1/planner/calculations');
  });

  it('keeps what wasn’t saved while the night rules are compared', async () => {
    const navigate = vi.spyOn(TestBed.inject(Router), 'navigateByUrl').mockResolvedValue(true);

    nightSwitch().click();
    await settle();
    await press('Compare night rules');

    expect(navigate.mock.calls[0][1]?.state?.['isUnsaved']).toBe(true);
    expect(TestBed.inject(UnsavedChanges).sentence()).toBeNull();

    await open();

    expect(nightSwitch().getAttribute('aria-checked')).toBe('false');
  });
});
