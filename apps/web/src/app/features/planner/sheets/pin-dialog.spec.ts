import { HttpTestingController } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { FORM_SURFACES } from '../../../shared/ui/forms';
import { Surfaces } from '../../../shared/ui/surface';
import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import { answer, press, setUpOrganise } from '../../library/select/organise-testing';
import type { ServerRow } from '../plates/plate-row';
import { PREVIEW_DELAY_MS } from './draft-preview';
import { PinDialog } from './pin-dialog';

const row = (id: string, place: number) =>
  ({
    plate: { run_id: id, number: id, name: 'Frame', has_copies: false },
    place,
    is_pinned: false,
    has_started: false,
  }) as unknown as ServerRow;

describe('PinDialog', () => {
  let http: HttpTestingController;

  beforeEach(async () => {
    sessionStorage.clear();
    TestBed.configureTestingModule({
      providers: [{ provide: FORM_SURFACES, useExisting: Surfaces }],
    });
    http = await setUpOrganise();
  });

  afterEach(cleanUpPage);

  it('stays open and says why when there is no plan with the pin', async () => {
    const rows = [row('1', 1), row('2', 2)];
    const opened = TestBed.inject(Surfaces).open(PinDialog, {
      kind: 'dialog',
      title: 'Pin to a place',
      data: { row: rows[0], rows },
    });
    let isClosed = false;

    void opened.closed.then(() => (isClosed = true));
    await settle();

    document.querySelectorAll<HTMLInputElement>('input[type="radio"]')[2].click();
    await settle();
    await new Promise((done) => setTimeout(done, PREVIEW_DELAY_MS + 50));
    await answer(http, '/api/v1/planner/previews', {
      took_too_long: false,
      headline: null,
      no_plan: { broken: [{ rule: 'deadline', plate: rows[0].plate, needed_s: null }] },
    });
    await press('Compare plans');

    expect(document.body.textContent).toContain('No plan is possible: 1 Frame');
    expect(document.body.textContent).toContain('The pin wasn’t saved.');
    expect(isClosed).toBe(false);
  });
});
