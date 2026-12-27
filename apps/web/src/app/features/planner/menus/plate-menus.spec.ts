import { HttpTestingController } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { FORM_SURFACES } from '../../../shared/ui/forms';
import { Surfaces } from '../../../shared/ui/surface';
import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import { answer, press, setUpOrganise } from '../../library/select/organise-testing';
import { plateRow, type ServerRow } from '../plates/plate-row';
import { PlateMenus } from './plate-menus';

const ROW = {
  plate: {
    run_id: 'run-1',
    plate_id: 'holder',
    project_id: 'box',
    number: '01',
    name: 'Holder',
    part_names: [],
    has_copies: false,
    try_number: 1,
  },
  place: 1,
  status: 'finished',
  lines: [],
  left_out: null,
  times: {},
  attempt_id: null,
} as unknown as ServerRow;

describe('PlateMenus', () => {
  let http: HttpTestingController;

  beforeEach(async () => {
    sessionStorage.clear();
    TestBed.configureTestingModule({
      providers: [{ provide: FORM_SURFACES, useExisting: Surfaces }],
    });
    http = await setUpOrganise();
  });

  afterEach(cleanUpPage);

  it('prints once more than the draft already says, and Undo goes back to that', async () => {
    const origin = document.body.appendChild(document.createElement('button'));

    void TestBed.inject(PlateMenus).open({ row: plateRow(ROW), origin });
    await answer(http, '/api/v1/planner/draft', {
      changes: [
        {
          is_used: true,
          change: { kind: 'print_again', project_id: 'box', plate_id: 'holder', times: 1 },
        },
      ],
    });
    await press('Print this plate again');
    await press('See the new plan');

    const saved = http.expectOne('/api/v1/planner/draft');

    expect(saved.request.body.changes[0].times).toBe(2);
    saved.flush({});
    await settle();
    await press('Undo');

    expect(http.expectOne('/api/v1/planner/draft').request.body.changes[0].times).toBe(1);
  });
});
