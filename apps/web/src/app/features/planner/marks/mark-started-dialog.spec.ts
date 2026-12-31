import { HttpTestingController } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { FORM_SURFACES } from '../../../shared/ui/forms';
import { Surfaces } from '../../../shared/ui/surface';
import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import { answer, button, press, setUpOrganise } from '../../library/select/organise-testing';
import { MarkStartedDialog } from './mark-started-dialog';

const FACTS = {
  plate: {
    run_id: 'run-1',
    plate_id: 'plate-1',
    project_id: 'box',
    project_name: 'Box',
    number: '01',
    name: 'Holder',
    part_names: [],
    copy_number: 1,
    has_copies: false,
    try_number: 1,
    is_demo: false,
  },
  can_start: true,
  why_not: null,
  busy_with: null,
  earliest_at: null,
  now: '2026-01-15T18:16:00Z',
  open_fit_check: null,
  spools: [
    {
      channel: 1,
      spool: { spool_id: 'black', label: 'Black A', code: 'B-04', colour_hex: null },
      is_planned: true,
      slot: 1,
    },
  ],
  duration_s: 3600,
};

const RECORD = '/api/v1/planner/runs/run-1/record';
const STARTED = '/api/v1/planner/runs/run-1/started';

describe('MarkStartedDialog', () => {
  let http: HttpTestingController;

  beforeEach(async () => {
    sessionStorage.clear();
    TestBed.configureTestingModule({
      providers: [{ provide: FORM_SURFACES, useExisting: Surfaces }],
    });
    http = await setUpOrganise();

    TestBed.inject(Surfaces).open(MarkStartedDialog, {
      kind: 'dialog',
      title: 'Mark as started',
      data: { runId: 'run-1' },
    });
    await answer(http, STARTED, FACTS);
  });

  afterEach(cleanUpPage);

  it('writes down the planned spool', async () => {
    await press('Mark as started');

    const request = http.expectOne(RECORD);

    expect(request.request.body.action).toBe('started');
    expect(request.request.body.lines).toEqual([{ channel: 1, spool_id: 'black' }]);
    // The time of the facts, not of this device.
    expect(Date.parse(request.request.body.started_at)).toBe(Date.parse(FACTS.now));
    request.flush({ id: 'a', undo_id: 'e' });
    await settle();
  });

  it('keeps the form and says why when the server says no', async () => {
    await press('Mark as started');
    await answer(
      http,
      RECORD,
      { code: 'another_print', detail: 'Another print runs.', status: 409, about_key: true },
      409,
    );

    expect(document.body.textContent).toContain('Another print runs.');
    expect(button('Mark as started')).toBeTruthy();
  });
});

it('quick rule 2 records a physical start in one tap without a slice or a spool', async () => {
  TestBed.configureTestingModule({
    providers: [{ provide: FORM_SURFACES, useExisting: Surfaces }],
  });
  const http = await setUpOrganise();
  TestBed.inject(Surfaces).open(MarkStartedDialog, {
    kind: 'dialog',
    title: 'Mark as started',
    data: { runId: 'run-1' },
  });
  await answer(http, STARTED, { ...FACTS, can_start: false, why_not: 'no_estimate', spools: [] });
  await press('Mark as started');
  const write = http.expectOne('/api/v1/planner/runs/run-1/record');
  expect(write.request.body.action).toBe('started');
  expect(Date.parse(write.request.body.started_at)).toBe(Date.parse(FACTS.now));
  expect(write.request.body.lines).toBeUndefined();
  write.flush({ id: 'a', undo_id: 'u' });
  await settle();
  cleanUpPage();
});
