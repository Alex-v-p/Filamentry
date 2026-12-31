import { effectSentences } from './words';
import { TestBed } from '@angular/core/testing';
import { FakeSurfaces } from '../../ui/forms/fake-surfaces';
import {
  DRAFT_FORM,
  answerPreviews,
  attempt,
  button,
  confirm,
  effect,
  element,
  facts,
  gramsField,
  http,
  open,
  press,
  previews,
  saves,
  setUpResultForm,
  settle,
  type,
  typeIn,
} from './result-form-testing';

setUpResultForm();

const log = '/api/v1/printer/attempts';

it.each([
  ['Save as good', 'good', '4.00'],
  ['Save failure', 'failed', null],
  ['Save with result open', 'unknown', null],
])('quick rule 2 allows 1 open + 1 %s without a name', async (label, result, grams) => {
  await open({ use: 'log' });
  await press(label!);
  previews(log + '/preview').forEach((request) => request.flush(effect()));
  await settle();

  const saved = http.expectOne(log);
  expect(saved.request.body).toMatchObject({
    name: null,
    result,
    lines: [{ grams }],
    started_at: null,
    ended_at: null,
  });
  expect(saved.request.body.status).toBeUndefined();
});

it('1 open + 1 Started on a model keeps it outside the queue', async () => {
  await open({ use: 'log', outsidePlan: true, about: { modelId: 'clip' } });
  http.expectOne('/api/v1/library/models/clip').flush({ name: 'Clip', parts: [] });
  http.expectOne('/api/v1/imports/models/clip/plates').flush({ plates: [] });
  await settle();
  await press('Started');
  previews(DRAFT_FORM).forEach((request) => request.flush(facts()));
  await settle();
  previews(log + '/preview').forEach((request) => request.flush(effect()));
  await settle();
  const saved = http.expectOne(log);
  expect(saved.request.body).toMatchObject({
    status: 'started',
    model_id: 'clip',
    outside_plan: true,
    planned_run_id: null,
    lines: [{ grams: null }],
  });
});

it.each([
  ['Confirm good', 'good', '4.00'],
  ['Confirm failed', 'failed', null],
  ['Save with result open', 'unknown', null],
])('1 tap on %s records only applicable grams', async (label, result, grams) => {
  await open(confirm);
  await press(label!);
  await answerPreviews();
  const [saved] = saves();
  expect(saved.request.body).toMatchObject({ patch: true, result, lines: [{ grams }] });
});

it('1 tap on saved grams + 1 entry + 1 Save change keeps thousandths', async () => {
  await open({ use: 'change', printId: 'print', focus: 'grams' }, facts(), {
    ...attempt,
    usage_confirmed: true,
    settlement_number: 2,
  });
  expect(document.activeElement).toBe(gramsField());
  await type('12.345');
  await answerPreviews();
  await press('Save change');
  expect(saves()[0].request.body).toMatchObject({
    patch: true,
    corrects: 2,
    lines: [{ grams: '12.345', provenance: 'manual' }],
  });
});

it('1 open + 1 Save explains invalid grams at the field and the action, preserving text', async () => {
  await open({ use: 'log' });
  const grams = gramsField();
  grams.value = '12,,5';
  grams.dispatchEvent(new Event('input', { bubbles: true }));
  await settle();
  button('Save as good').click();
  await settle();

  const summary = element.querySelector('app-submit-summary')!;
  expect(summary.querySelectorAll('button')).toHaveLength(1);
  summary.querySelector('button')!.click();
  await settle();
  expect(document.activeElement).toBe(grams);
  expect(grams.value).toBe('12,,5');
  expect(grams.getAttribute('aria-invalid')).toBe('true');
  expect(grams.getAttribute('aria-describedby')).toContain('result-grams-0-help');
  expect(summary.textContent).toContain('Enter a number');
  http.expectNone(log);

  await type('0');
  expect(summary.querySelector('button')).toBeNull();
  expect(grams.hasAttribute('aria-invalid')).toBe(false);
});

it('opens an older print at its piece count and saves only the answered part', async () => {
  const part = {
    revision_id: 'clip',
    good: null,
    failed: null,
    fit: null,
  };
  await open(
    { use: 'change', printId: 'print', focus: 'pieces' },
    facts({
      parts: [
        {
          ...part,
          model_name: 'Clip',
          part_name: 'Clip',
          revision_label: 'A',
          copies: 4,
          asks_fit: false,
        },
      ],
      saved: {
        result: 'good',
        parts: [part],
        saved_at: null,
        before_the_end: false,
        lines: [
          {
            spool_id: 'black-a',
            channel: 1,
            grams: '4',
            provenance: 'manual',
            after_weigh_in_g: null,
            part_after_unknown: false,
          },
        ],
      },
    }),
    { ...attempt, owner_result: 'good', usage_confirmed: true, settlement_number: 1 },
  );
  const field = element.querySelector<HTMLInputElement>('app-parts-question input')!;
  expect(document.activeElement).toBe(field);
  await typeIn(field, '3');
  await answerPreviews();
  await press('Save change');
  const writes = saves();
  expect(writes).toHaveLength(1);
  const body = writes[0].request.body;
  expect(body).toMatchObject({
    patch: true,
    corrects: 1,
    contents: [{ revision_id: 'clip', good: 3, failed: 1 }],
  });
  expect(body.lines).toBeUndefined();
  expect(body.times).toBeUndefined();
});

it('More + one piece entry + Save refuses an impossible count without clamping it', async () => {
  await open(
    confirm,
    facts({
      parts: [
        {
          revision_id: 'clip',
          model_name: 'Clip',
          part_name: 'Clip',
          revision_label: 'A',
          copies: 4,
          good: null,
          failed: null,
          fit: null,
          asks_fit: false,
        },
      ],
    }),
  );
  element.querySelector<HTMLElement>('app-result-fields summary')!.click();
  const field = element.querySelector<HTMLInputElement>('app-parts-question input')!;
  field.value = '5';
  field.dispatchEvent(new Event('input'));
  await settle();
  element.querySelector<HTMLButtonElement>('[data-result-save]')!.click();
  await settle();
  expect(field.value).toBe('5');
  expect(element.querySelector('app-submit-summary')!.textContent).toContain('Enter 0 to 4');
  expect(saves()).toHaveLength(0);
});

it('asks before Started drops typed grams and keeps them on Keep editing', async () => {
  await open({ use: 'log', about: { modelId: 'clip' } });
  http.expectOne('/api/v1/library/models/clip').flush({ name: 'Clip', parts: [] });
  http.expectOne('/api/v1/imports/models/clip/plates').flush({ plates: [] });
  await settle();
  await type('9');
  await press('Started');
  const dialog = TestBed.inject(FakeSurfaces).current!;
  expect(dialog.element.textContent).toContain('grams');
  http.expectNone(log);
  http.expectNone(DRAFT_FORM);
  dialog.element.querySelector<HTMLElement>('[data-surface-focus]')!.click();
  await settle();
  expect(gramsField().value).toBe('9');
  await press('Started');
  const again = TestBed.inject(FakeSurfaces).current!;
  [...again.element.querySelectorAll('button')]
    .find((b) => b.textContent.includes('Discard'))!
    .click();
  await settle();
  http.expectOne(DRAFT_FORM).flush(facts());
  await settle();
  previews(log + '/preview').forEach((request) => request.flush(effect()));
  await settle();
  expect(http.expectOne(log).request.body).toMatchObject({
    status: 'started',
    lines: [{ grams: null }],
  });
});

it('checks for discarded grams when Enter records a start', async () => {
  await open({ use: 'log' });
  await type('9');
  await press('Still printing');
  http.expectOne(DRAFT_FORM).flush(facts());
  await settle();
  const field = element.querySelector('app-printed-field input')!;
  field.dispatchEvent(
    new KeyboardEvent('keydown', { bubbles: true, cancelable: true, key: 'Enter' }),
  );
  await settle();
  expect(TestBed.inject(FakeSurfaces).current?.element.textContent).toContain('discard your grams');
  http.expectNone(log);
});

it('starts with one and keeps the count when a shortcut conflicts', async () => {
  await open(
    confirm,
    facts({
      parts: [
        {
          revision_id: 'clip',
          model_name: 'Clip',
          part_name: 'Clip',
          revision_label: 'A',
          copies: 4,
          good: null,
          failed: null,
          fit: null,
          asks_fit: false,
        },
      ],
    }),
  );
  const field = element.querySelector<HTMLInputElement>('app-parts-question input')!;
  await typeIn(field, '');
  element.querySelector<HTMLElement>('[aria-label="One more"]')!.click();
  await settle();
  expect(field.value).toBe('1');
  await typeIn(field, '9');
  await press('Confirm failed');
  await settle();
  expect(field.value).toBe('9');
  expect(document.activeElement).toBe(field);
  expect(saves()).toHaveLength(0);
});

it('does not silently save partly good when Failed conflicts with a valid count', async () => {
  await open(
    confirm,
    facts({
      parts: [
        {
          revision_id: 'clip',
          model_name: 'Clip',
          part_name: 'Clip',
          revision_label: 'A',
          copies: 4,
          good: null,
          failed: null,
          fit: null,
          asks_fit: false,
        },
      ],
    }),
  );
  const field = element.querySelector<HTMLInputElement>('app-parts-question input')!;
  await typeIn(field, '2');
  await answerPreviews();
  await press('Confirm failed');
  expect(field.value).toBe('2');
  expect(saves()).toHaveLength(0);
  expect(element.textContent).toContain('would replace your piece counts');
});
it('keeps Started pending until the only plate arrives', async () => {
  await open({ use: 'log', about: { modelId: 'clip' } });
  await press('Started');
  previews(DRAFT_FORM).forEach((r) => r.flush(facts()));
  await settle();
  expect(element.textContent).toContain('Checking the plate');
  http.expectNone(log);
  http.expectOne('/api/v1/library/models/clip').flush({ name: 'Clip', parts: [] });
  http
    .expectOne('/api/v1/imports/models/clip/plates')
    .flush({ plates: [{ name: 'One', plate_id: 'only' }] });
  await settle();
  const [details] = previews(DRAFT_FORM);
  expect(details.request.body.plate_id).toBe('only');
  details.flush(facts());
  await settle();
  previews(log + '/preview').forEach((r) => r.flush(effect()));
  await settle();
  expect(http.expectOne(log).request.body).toMatchObject({ plate_id: 'only', status: 'started' });
});

it('states a remaining upper bound once', () => {
  const preview = effect();
  Object.assign(preview.spools[0], { before_g: '148', after_g: '148', after_is_at_most: true });
  expect(effectSentences(preview, false)).toContain('Black A stays at most 148 g.');
});
