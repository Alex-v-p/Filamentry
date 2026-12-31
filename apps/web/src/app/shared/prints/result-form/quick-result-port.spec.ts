import { HttpTestingController } from '@angular/common/http/testing';
import { facts as formFacts, PRINT } from './result-form-testing';
import { TestBed } from '@angular/core/testing';

import { quickFixtures } from '../../../core/api/quick-fixtures';
import { FakeSurfaces } from '../../ui/forms/fake-surfaces';
import { PrintResultForms } from './print-result-forms';
import { QUICK_RESULT_PORT, QuickResultCard } from './quick-result-port';
import { mockQuickResultPort } from './quick-result-testing';
import type { ResultFormInput, ResultFormOutcome } from './result-form-types';
import {
  answerFacts,
  answerPreviews,
  attempt,
  confirm,
  openInDrawer,
  outcomes,
  press,
  saves,
  setUpResultForm,
  settle,
} from './result-form-testing';

setUpResultForm();

const facts = quickFixtures.estimate;
const input: ResultFormInput = { use: 'confirm', printId: facts.attempt_id! };
const outcome: ResultFormOutcome = {
  kind: 'saved',
  printId: input.printId,
  stillOpen: false,
  undoEventId: quickFixtures.saved.undo.id,
  undo: quickFixtures.saved.undo,
};

it('1 tap on the compact card sends only the same identity and intent as commit', async () => {
  const port = mockQuickResultPort(outcome);
  TestBed.overrideProvider(QUICK_RESULT_PORT, { useValue: port });
  const fixture = TestBed.createComponent(QuickResultCard);
  fixture.componentRef.setInput('input', input);
  fixture.componentRef.setInput('facts', facts);
  const completed = vi.fn();
  fixture.componentInstance.completed.subscribe(completed);
  fixture.detectChanges();
  const button = fixture.nativeElement.querySelector('button') as HTMLButtonElement;
  button.click();
  button.click();
  await settle();

  const seen = { ...input, basis: facts.basis, version: facts.version! };
  expect(port.calls).toEqual([{ input: seen, action: 'good' }]);
  expect(completed).toHaveBeenCalledExactlyOnceWith(outcome);
  const result = await TestBed.inject(PrintResultForms).commit(seen, 'good', button);
  expect(port.calls[1]).toEqual(port.calls[0]);
  expect(result).toEqual(outcome);
});

it('1 tap opens the same sheet for a required repair and preserves old Undo ids', async () => {
  const port = mockQuickResultPort('repair');
  TestBed.overrideProvider(QUICK_RESULT_PORT, { useValue: port });
  const service = TestBed.inject(PrintResultForms);
  const open = vi.spyOn(service, 'open').mockResolvedValue({
    kind: 'saved',
    printId: input.printId,
    stillOpen: false,
    undoEventId: quickFixtures.saved.undo.id,
  });

  expect(await service.commit(input, 'failed', document.body)).toEqual(outcome);
  expect(open).toHaveBeenCalledOnce();
  expect(port.calls).toEqual([{ input, action: 'failed' }]);
});

it('a repaired quick choice and the expanded sheet send the same request and return the same Undo', async () => {
  const saved = { ...attempt, owner_result: 'good', settlement_complete: true, undo_id: 'undo' };
  await openInDrawer(confirm);
  await press('Confirm print');
  await answerPreviews();
  const [expanded] = saves();
  expanded.flush(saved);
  await settle();

  const forms = TestBed.inject(PrintResultForms);
  vi.spyOn(TestBed.inject(QUICK_RESULT_PORT), 'commit').mockResolvedValueOnce('repair');
  const result = forms.commit(confirm, 'good', document.body);
  await settle();
  await answerFacts();
  const drawer = TestBed.inject(FakeSurfaces).current!.element;
  drawer.querySelector<HTMLButtonElement>('button.pri')!.click();
  await settle();
  await answerPreviews();
  const [compact] = saves();
  expect(compact.request.body).toEqual(expanded.request.body);
  compact.flush(saved);
  await settle();

  expect(await result).toEqual(outcomes[0]);
  expect(outcomes[0].undo).toEqual({ kind: 'printer', id: 'undo' });
});

it('never saves a replacement spool behind a card showing the old one', async () => {
  const forms = TestBed.inject(PrintResultForms);
  const open = vi.spyOn(forms, 'open').mockResolvedValue({ kind: 'later' });
  const result = forms.commit(
    { ...confirm, displayed: { spools: ['Other spool'] } },
    'good',
    document.body,
  );
  await settle();
  const http = TestBed.inject(HttpTestingController);
  http.expectOne(PRINT + '/form').flush(formFacts());
  http.expectOne(PRINT).flush(attempt);
  await settle();
  http.expectNone((request) => request.method === 'POST');
  expect(open).toHaveBeenCalledOnce();
  await result;
});

it('shows a failed planned attempt with usage and immediate corrections', async () => {
  const { SavedMessages } = await import('./saved-messages');
  const { ResultReceipt } = await import('./result-receipt');
  const { attempt, effect } = await import('./result-form-testing');
  TestBed.inject(SavedMessages).saved({
    use: 'confirm',
    view: {
      ...attempt,
      owner_result: 'failed',
      usage_lines: [],
      planned_run_id: 'run',
      contents: [],
      undo_id: 'undo',
    },
    effect: effect(),
    name: 'Clip',
    isPhone: true,
  });
  const fixture = TestBed.createComponent(ResultReceipt);
  fixture.detectChanges();
  const text = fixture.nativeElement.textContent;
  await settle();
  const queue = TestBed.inject(HttpTestingController).expectOne('/api/v1/planner/queue/forecast');
  queue.flush({
    items: [{ item_id: 'item', version: 4 }],
    rows: [{ item_id: 'item', run_id: 'next', retry_for: 'print', state: 'waiting', reasons: [] }],
  });
  await settle();
  fixture.detectChanges();
  const remove = [...fixture.nativeElement.querySelectorAll('button')].find((button) =>
    button.textContent.includes('Remove retry'),
  );
  expect(remove).toBeDefined();
  remove.click();
  await settle();
  expect(
    TestBed.inject(HttpTestingController).expectOne('/api/v1/planner/queue/item').request.body,
  ).toEqual({ operation: 'remove_retry', failed_print_id: 'print', version: 4 });
  for (const word of [
    'Failed',
    'Retry waiting',
    'Enter grams',
    'Some pieces worked',
    'Undo',
    '183 g',
    '179 g',
  ])
    expect(text).toContain(word);
});

it('coalesces only the same action on the same displayed draft', async () => {
  const port = TestBed.inject(QUICK_RESULT_PORT);
  const input = { ...confirm, basis: 'one' };
  const first = port.commit(input, 'good', document.body);
  expect(port.commit({ ...input }, 'good', document.body)).toBe(first);
  const changed = { ...input, basis: 'two' };
  const second = port.commit(changed, 'good', document.body);
  expect(second).not.toBe(first);
  expect(await second).toBe('repair');
  expect(port.reason?.(changed)).toContain('already saving');
  const http = TestBed.inject(HttpTestingController);
  http.expectOne(PRINT + '/form').flush(formFacts());
  http.expectOne(PRINT).flush(attempt);
  expect(await first).toBe('repair');
  http.expectNone((request) => request.method === 'POST');
});

it('one Started tap keeps the displayed spool when the plan changes', async () => {
  const service = TestBed.inject(PrintResultForms);
  const open = vi.spyOn(service, 'open').mockResolvedValue({ kind: 'later' });
  const api = TestBed.inject(HttpTestingController);
  const saved = service.commit(
    {
      use: 'log',
      about: { plannedRunId: 'run' },
      basis: 'shown',
      displayed: { ids: ['shown-a'], spools: ['Black B'] },
    },
    'started',
    document.body,
  );
  const path = '/api/v1/printer/attempts';
  api.expectOne(path + '/draft-form').flush(formFacts({ basis: 'new' }));
  await settle();
  api
    .match(path + '/preview')
    .forEach((r) => r.flush({ spools: [], is_saved_as: 'started', held_unknown_spool: false }));
  await settle();
  const request = api.expectOne('/api/v1/planner/runs/run/record');
  expect(request.request.body).toMatchObject({
    planned_run_id: 'run',
    action: 'started',
    lines: [{ spool_id: 'shown-a', grams: null }],
  });
  request.flush({ ...attempt, owner_result: null, undo_id: 'undo' });
  await settle();
  expect(await saved).toMatchObject({
    kind: 'saved',
    notice: 'Started with Black B. The plan now shows Black A.',
  });
  expect(open).not.toHaveBeenCalled();
});
