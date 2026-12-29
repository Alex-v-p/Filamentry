import { HttpTestingController } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { QuickPrints } from './quick-prints';
import {
  DRAFT_FORM,
  PRINT,
  attempt,
  effect,
  facts,
  setUpResultForm,
  settle,
} from './result-form-testing';

setUpResultForm();

it.each(['started', 'good', 'failed', 'unknown'] as const)(
  'records %s in one tap on the next plate, even when tapped again during save',
  async (action) => {
    const http = TestBed.inject(HttpTestingController);
    const port = TestBed.inject(QuickPrints);
    const input = {
      use: 'log' as const,
      about: { plateId: 'plate', plannedRunId: 'run' },
    };
    const saved = port.commit(input, action);
    const again = port.commit(input, action);
    http.expectOne(DRAFT_FORM).flush(facts({ attempt_id: null, version: null }));
    await settle();
    http.expectOne('/api/v1/printer/attempts/preview').flush(effect());
    await settle();
    const write = http.expectOne('/api/v1/planner/runs/run/record');
    expect(write.request.headers.get('Idempotency-Key')).toBeTruthy();
    expect(write.request.body).toMatchObject({
      action,
      lines: [{ grams: action === 'good' ? '4.00' : null }],
    });
    write.flush({ ...attempt, undo_id: 'undo' });
    await settle();
    expect(await saved).toMatchObject({ kind: 'saved', undoEventId: 'undo' });
    expect(await again).toEqual(await saved);
    http.verify();
  },
);

it('asks for review instead of saving a newer print in one tap', async () => {
  const http = TestBed.inject(HttpTestingController);
  const saved = TestBed.inject(QuickPrints).commit(
    { use: 'confirm', printId: 'print', version: 2 },
    'good',
  );
  http.expectOne(PRINT).flush(attempt);
  http.expectOne(PRINT + '/form').flush(facts());
  expect(await saved).toBe('repair');
  http.verify();
});

it.each(['good', 'failed'] as const)('one tap finishes a manual start as %s', async (action) => {
  const http = TestBed.inject(HttpTestingController);
  const outcome = TestBed.inject(QuickPrints).commit(
    { use: 'confirm', printId: 'print', version: 3 },
    action,
  );
  http.expectOne(PRINT).flush({
    ...attempt,
    origin: 'manual',
    state: 'running',
    planned_run_id: 'run',
  });
  http.expectOne(PRINT + '/form').flush(
    facts({
      said: 'by_hand',
      proposal: { result: null, lines: [], parts: [], saved_at: null, before_the_end: false },
    }),
  );
  await settle();
  http.expectOne(PRINT + '/confirm/preview').flush(effect());
  await settle();
  const write = http.expectOne('/api/v1/planner/runs/run/record');
  expect(write.request.body).toMatchObject({
    action,
    attempt_id: 'print',
    version: 3,
    lines: [{ grams: action === 'good' ? '4.00' : null }],
  });
  write.flush({ ...attempt, owner_result: action, undo_id: 'undo' });
  await settle();
  expect(await outcome).toMatchObject({ kind: 'saved', printId: 'print' });
  http.verify();
});
