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
