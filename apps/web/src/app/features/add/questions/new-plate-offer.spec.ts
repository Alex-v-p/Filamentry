/** "Check and add" can't take what is on a new plate, so it must not offer one. */
import { HttpTestingController } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import { answer, setUpOrganise } from '../../library/select/organise-testing';
import { ReviewPage } from '../review/review-page';

const PLACE = {
  code: 'which_plate',
  is_required: false,
  choices: [{ kind: 'plate', model_id: 'm1', model_name: 'Sleeve', plate_id: 'p4' }],
  shapes: [],
  files: [],
  plates: [],
};

const FILES = {
  ...PLACE,
  code: 'plate_per_file',
  choices: [],
  files: [{ import_id: 'one', file_name: 'one.gcode', sliced_plate: null, reasons: [] }],
};

const DETAIL = {
  id: 'one',
  version: 1,
  status: 'ready',
  file_name: 'one.gcode',
  goes_with: [],
  draft: { tags: [] },
  filled_in: { suggested_tags: [] },
  stored_file_id: 'stored',
  review: {
    questions: [PLACE, FILES],
    parts: [
      { name: 'Front', object_keys: ['front'], object_names: ['Front'] },
      { name: 'Rear', object_keys: ['rear'], object_names: ['Rear'] },
    ],
    plates: [],
    revisions: [],
    can_save: true,
    waiting_for: [],
    outcome_key: 'outcome-1',
    ticks_cleared: false,
    problem_code: null,
  },
  next_question: null,
};

describe('ReviewPage with a model of several parts', () => {
  afterEach(() => cleanUpPage());

  it('offers no new plate, neither for the file nor per sliced file', async () => {
    sessionStorage.clear();
    const http: HttpTestingController = await setUpOrganise();
    const fixture = TestBed.createComponent(ReviewPage);

    fixture.componentRef.setInput('importId', 'one');
    await settle();
    await answer(http, '/api/v1/imports/files/one', DETAIL);

    const page: HTMLElement = fixture.nativeElement;

    expect(page.querySelector('app-which-plate')).not.toBeNull();
    expect(page.querySelector('app-plate-per-file')).not.toBeNull();
    expect(page.textContent).not.toContain('A new plate');
  });
});
