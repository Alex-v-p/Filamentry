import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ApplicationRef, Component, inject } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import { PendingSaves } from '../../../core/saves/pending-saves';
import { forgetKeptSaves, problemBody } from '../../../core/saves/save-testing';
import { FORM_SURFACES } from '../../../shared/ui/forms/pickers/form-surfaces';
import { Surfaces } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { button, loseConnection, press, pressEscape, settingsView } from '../testing';
import { type DatesView, rowTitle } from './date-words';
import { DatesSection } from './dates-section';
import { PlanningRecord } from './planning-record';

const DATES = '/api/v1/planner/dates';

const AWAY: DatesView = {
  id: 'dates-1',
  kind: 'away',
  first_day: '2026-01-24',
  from_time: '08:00',
  last_day: '2026-01-25',
  until_time: '20:00',
  is_demo: false,
  version: 2,
};

@Component({
  imports: [DatesSection],
  providers: [PlanningRecord],
  template: `
    @if (record.resource.data()) {
      <app-dates-section />
    }
  `,
})
class Page {
  protected readonly record = inject(PlanningRecord);
}

@Component({ template: '' })
class Empty {}

async function openPage(rows: DatesView[] = []) {
  TestBed.configureTestingModule({
    providers: [
      provideHttpClient(),
      provideHttpClientTesting(),
      { provide: FORM_SURFACES, useExisting: Surfaces },
      provideRouter([
        { path: 'settings/planning', component: Page },
        { path: 'library', component: Empty },
      ]),
    ],
  });

  const http = TestBed.inject(HttpTestingController);
  const app = TestBed.inject(ApplicationRef);
  const harness = await RouterTestingHarness.create();

  const answerPage = async (dates: DatesView[]) => {
    http.expectOne('/api/v1/planner/settings').flush(settingsView());
    await app.whenStable();
    http.expectOne((request) => request.url === DATES).flush({ items: dates });
    await app.whenStable();
  };

  await harness.navigateByUrl('/settings/planning');
  await answerPage(rows);

  const inputs = () => [...document.querySelectorAll<HTMLInputElement>('app-dates-dialog input')];

  const type = async (index: number, text: string) => {
    inputs()[index].value = text;
    inputs()[index].dispatchEvent(new Event('input'));
    inputs()[index].dispatchEvent(new Event('blur'));
    await app.whenStable();
  };

  const fillIn = async () => {
    await type(0, '24/01/2026');
    await type(1, '08:00');
    await type(2, '25/01/2026');
    await type(3, '20:00');
  };

  const submit = async () => {
    document.querySelector('app-dates-dialog form')!.dispatchEvent(new Event('submit'));
    await app.whenStable();
  };

  const isListRead = () => http.match((request) => request.url === DATES).length === 1;

  return { http, app, harness, answerPage, inputs, type, fillIn, submit, isListRead };
}

afterEach(() => {
  forgetKeptSaves();
  document.querySelectorAll('.cdk-overlay-container').forEach((element) => element.remove());
});

describe('dates away and at home', () => {
  it('uses the short date and keeps a year for recorded dates or dates outside this year', () => {
    const day = { ...AWAY, last_day: AWAY.first_day };

    expect(rowTitle(day, '2026-01-15')).toBe('Sat 24 Jan, 08:00 to 20:00');
    expect(rowTitle(day, '2027-01-15')).toBe('24 Jan 2026, 08:00 to 20:00');
    expect(rowTitle({ ...day, is_demo: true }, '2026-01-15')).toBe(
      'Sat 24 Jan 2026, 08:00 to 20:00',
    );
  });

  it('are added from the dialog, and the list is read again', async () => {
    const { http, app, inputs, fillIn, submit, isListRead } = await openPage();

    await press(button('Add dates'));
    await fillIn();
    await submit();

    const sent = http.expectOne(DATES);

    expect(sent.request.method).toBe('POST');
    expect(sent.request.body).toEqual({
      kind: 'away',
      first_day: '2026-01-24',
      from_time: '08:00',
      last_day: '2026-01-25',
      until_time: '20:00',
    });
    sent.flush({ ...AWAY, event_id: 'event-1' });
    await app.whenStable();

    expect(inputs()).toHaveLength(0);
    await vi.waitFor(() => expect(isListRead()).toBe(true));
  });

  it('are changed with the loaded version', async () => {
    const { http, type, submit } = await openPage([AWAY]);

    await press(button('Change 24 and 25 January'));
    await type(3, '21:00');
    await submit();

    expect(http.expectOne(`${DATES}/dates-1`).request.body).toMatchObject({
      until_time: '21:00',
      version: 2,
    });
  });

  it('are removed at once, and Undo puts them back', async () => {
    const { http, app, isListRead } = await openPage([AWAY]);
    const success = vi.spyOn(TestBed.inject(Toasts), 'success');

    await press(button('Remove 24 and 25 January'));
    http.expectOne(`${DATES}/dates-1`).flush({ event_id: 'event-1' });
    await vi.waitFor(() => expect(success).toHaveBeenCalled());
    await app.whenStable();
    expect(isListRead()).toBe(true);

    success.mock.calls[0][1]!.action!.run!();
    await vi.waitFor(() => http.expectOne('/api/v1/planner/undo/event-1').flush({}));
    await app.whenStable();
    await vi.waitFor(() => expect(isListRead()).toBe(true));
  });

  it('close at once with Escape when nothing was typed, and ask after a change', async () => {
    const { inputs, type } = await openPage();

    await press(button('Add dates'));
    await type(1, '8');
    await pressEscape();
    expect(button('Keep editing')).toBeTruthy();

    await press(button('Keep editing'));
    await type(1, '');
    await pressEscape();
    expect(inputs()).toHaveLength(0);
  });

  it('close without a question after a lost answer, and open again when not saved', async () => {
    const { http, app, harness, answerPage, inputs, fillIn, submit } = await openPage();

    await press(button('Add dates'));
    await fillIn();
    await submit();

    const sent = http.expectOne(DATES);
    const key = sent.request.headers.get('Idempotency-Key');

    sent.error(new ProgressEvent('error'));

    const lookUp = await vi.waitFor(() => http.expectOne(`/api/v1/system/saves/${key}/outcome`));

    await app.whenStable();
    await press(button('Close'));
    expect(inputs()).toHaveLength(0);

    await harness.navigateByUrl('/library');
    lookUp.flush({ state: 'closed', result: null, problem: null });
    await vi.waitFor(() => expect(TestBed.inject(PendingSaves).unsaved()).toHaveLength(1));
    TestBed.inject(PendingSaves).unsaved()[0].reopen();

    await vi.waitFor(() => expect(inputs()).toHaveLength(4));
    await answerPage([]);
    expect(inputs()[1].value).toBe('08:00');
  });

  it('say which end lies in the sleep hours, under that time', async () => {
    const { http, app, inputs, fillIn, submit } = await openPage();

    await press(button('Add dates'));
    await press(button('Home at other times'));
    await fillIn();
    await submit();
    http.expectOne(DATES).flush(
      {
        ...problemBody('asleep_at_end', 422, 'These hours are in your sleep hours.', [
          { field: 'from_time', message: 'asleep_at_end' },
        ]),
        context: { sleep_from: '23:00', sleep_until: '07:00' },
      },
      { status: 422, statusText: 'Unprocessable' },
    );
    await app.whenStable();

    await vi.waitFor(() =>
      expect(inputs().map((input) => input.getAttribute('aria-invalid'))).toEqual([
        null,
        null,
        null,
        'true',
      ]),
    );
    expect(document.querySelector('app-dates-dialog')!.textContent).toContain('from 23:00');
  });

  it('are not sent without a connection', async () => {
    const { http, fillIn, submit, inputs } = await openPage();

    await press(button('Add dates'));
    await fillIn();
    await loseConnection();
    await submit();

    http.expectNone(DATES);
    expect(inputs()[1].value).toBe('08:00');
  });
});
