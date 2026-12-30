/** The log and its lines, and the times of a print that was logged by hand. */
import type { AttemptView } from './api-types';
import {
  DRAFT_FORM,
  answerFacts,
  answerPreviews,
  attempt,
  button,
  element,
  facts,
  fixture,
  http,
  open,
  press,
  saves,
  setUpResultForm,
  settle,
  typeIn,
} from './result-form-testing';
import { momentProblem } from './print-times';

setUpResultForm();

const STARTED_AT = '2026-01-15T18:00:21Z';

const ENDED_AT = '2026-01-15T18:30:09Z';

const byHand: AttemptView = { ...attempt, origin: 'manual', started_at: STARTED_AT };

const handFacts = facts({
  said: 'by_hand',
  end: { ended_by: ENDED_AT, earliest_at: ENDED_AT, is_seen: true },
});

function timeFields() {
  const [startDay, startTime, endDay, endTime] =
    element.querySelectorAll<HTMLInputElement>('app-times-fields input');

  return { startDay, startTime, endDay, endTime };
}

async function change(field: HTMLInputElement, value: string): Promise<void> {
  await typeIn(field, value);
  field.dispatchEvent(new Event('blur'));
  await settle();
}

async function openChange(): Promise<void> {
  await open({ use: 'change', printId: 'print' }, handFacts, byHand);
  await press('Good');
}

async function saveChange() {
  await press('Save change');
  await answerPreviews();

  return saves();
}

it('shows the saved times and keeps the start when only the end changes', async () => {
  await openChange();

  expect(timeFields().startTime.value).toBe('19:00');
  expect(timeFields().endTime.value).toBe('19:30');

  await change(timeFields().endDay, '16 Jan 2026');

  const [save] = await saveChange();

  expect(save.request.body.times).toEqual({
    started_at: STARTED_AT,
    ended_at: '2026-01-16T18:30:00.000Z',
  });
});

it('erases a time only when both its fields are emptied', async () => {
  await openChange();
  await change(timeFields().startTime, '');

  expect(await saveChange()).toEqual([]);
  expect(timeFields().startTime.getAttribute('aria-invalid')).toBe('true');

  await change(timeFields().startDay, '');

  const [save] = await saveChange();

  expect(save.request.body.times).toEqual({ started_at: null, ended_at: ENDED_AT });
});

it('saves no time that can’t be read or doesn’t exist', async () => {
  await openChange();
  await change(timeFields().startDay, '');
  await change(timeFields().startTime, '1x');
  expect(await saveChange()).toEqual([]);
  expect(timeFields().startTime.value).toBe('1x');

  // The clock goes from 02:00 to 03:00 that night.
  await change(timeFields().startDay, '30 Mar 2025');
  await change(timeFields().startTime, '02:30');
  expect(await saveChange()).toEqual([]);
});

it('locks the times while saving', async () => {
  await openChange();
  await change(timeFields().endTime, '19:45');
  await press('Save change');

  expect(timeFields().endTime.readOnly).toBe(true);
});

const log = { use: 'log', about: { name: 'Desk hook' } } as const;

it('marks a future day and a future time beside their fields before saving', async () => {
  vi.setSystemTime(new Date('2026-01-15T18:00:00Z'));
  await open(log, facts({ is_demo: false }));
  const { endDay, endTime } = timeFields();

  const feedback = (field: HTMLInputElement) =>
    element.querySelector(`[id="${field.getAttribute('aria-describedby')}"]`)?.textContent;

  await change(endDay, '16 Jan 2026');
  expect(feedback(endDay)).toContain('A print cannot be logged in the future.');

  await change(endDay, '15 Jan 2026');
  await change(endTime, '19:01');
  expect(feedback(endTime)).toContain('A print cannot be logged in the future.');

  await press('Primary action');
  http.expectNone('/api/v1/printer/attempts');
  await change(endTime, '19:00');
  expect(endTime.getAttribute('aria-invalid')).toBeNull();
});

it('asks for the day beside the field when leaving a time without its day', async () => {
  await open(log);
  await change(timeFields().endTime, '19:30');

  const endDay = timeFields().endDay;
  const describedBy = endDay.getAttribute('aria-describedby');

  expect(endDay.getAttribute('aria-invalid')).toBe('true');
  expect(element.querySelector(`[id="${describedBy}"]`)?.textContent).toContain('Enter the day.');

  await change(endDay, '15 Jan 2026');

  expect(endDay.getAttribute('aria-invalid')).toBeNull();
});

it('saves no print with the lines of an earlier draft', async () => {
  await open(log);
  await press('Still printing');
  await press('Primary action');
  http.expectNone('/api/v1/printer/attempts');

  http.expectOne(DRAFT_FORM).flush(
    { code: 'broken', detail: 'Why.' },
    {
      status: 500,
      statusText: 'Broken',
    },
  );
  await settle();
  await press('Primary action');
  http.expectNone('/api/v1/printer/attempts');
  expect(button('Try again')).toBeDefined();

  await press('Try again');
  await answerFacts();
  await press('Primary action');
  await answerPreviewsOfLog();
  http.expectOne('/api/v1/printer/attempts');
});

async function answerPreviewsOfLog(): Promise<void> {
  http
    .match('/api/v1/printer/attempts/preview')
    .filter((request) => !request.cancelled)
    .forEach((request) =>
      request.flush({ spools: [], is_saved_as: 'done', held_unknown_spool: false }),
    );
  await settle();
}

it('asks for the lines of the kept answers when it is opened again', async () => {
  await open(log);
  await press('Still printing');
  await answerFacts();
  await press('Primary action');
  await answerPreviewsOfLog();
  expect(http.match('/api/v1/printer/attempts')).toHaveLength(1);

  // The answer never comes, so the form keeps its answers for the next time.
  await settle(16_000);
  fixture.destroy();
  await open(log);

  const [draft] = http.match(DRAFT_FORM);

  expect(draft.request.body).toMatchObject({ status: 'started' });
});

// Quick plan §2 keeps each unallocated colour editable, including untouched blanks.
it('saves both unknown colours with distinct IDs', async () => {
  const unknown = {
    ...facts().lines[0],
    spool: null,
    channel: null,
    suggested_g: null,
    estimate_g: null,
  };

  await open(log, facts({ lines: [unknown, unknown] }));
  await press('Primary action');
  await answerPreviewsOfLog();

  const save = http.expectOne('/api/v1/printer/attempts');

  expect(save.request.body.lines).toEqual([
    expect.objectContaining({ spool_id: null, grams: null, line_id: expect.any(String) }),
    expect.objectContaining({ spool_id: null, grams: null, line_id: expect.any(String) }),
  ]);
  expect(save.request.body.lines[0].line_id).not.toBe(save.request.body.lines[1].line_id);
});

it('asks for the half that is missing, and allows both to be empty', () => {
  expect(momentProblem({ day: '', time: '18:00' })).toEqual({ day: 'Enter the day.' });
  expect(momentProblem({ day: '2026-01-15', time: '' })).toEqual({ time: 'Enter the time.' });
  expect(momentProblem({ day: '', time: '' })).toBeNull();
});
