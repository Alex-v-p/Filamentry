import { HttpTestingController } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';

import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import { answer, button, press, setUpOrganise } from '../../library/select/organise-testing';
import type { ImportDetail } from '../data/import-types';
import { viewFor } from './import-page';
import { QuestionPage } from './question-page';

const FILE = '/api/v1/imports/files/one';

const PROJECT_QUESTION = {
  code: 'which_project',
  is_required: false,
  choices: [],
  shapes: [],
  files: [],
  plates: [],
};

function detail(): ImportDetail {
  return {
    id: 'one',
    version: 1,
    status: 'needs_you',
    file_name: 'enclosure.3mf',
    draft: { tags: [] },
    review: {
      questions: [PROJECT_QUESTION],
      parts: [],
      plates: [],
      revisions: [],
      can_save: false,
      waiting_for: ['answer'],
      outcome_key: 'outcome-1',
      ticks_cleared: false,
      problem_code: null,
    },
    next_question: PROJECT_QUESTION,
  } as unknown as ImportDetail;
}

describe('QuestionPage', () => {
  let http: HttpTestingController;
  let fixture: ComponentFixture<QuestionPage>;

  beforeEach(async () => {
    http = setUpOrganise();
    fixture = TestBed.createComponent(QuestionPage);
    fixture.componentRef.setInput('importId', 'one');
    await settle();
    await answer(http, FILE, detail());
  });

  afterEach(() => cleanUpPage(fixture));

  it('offers to add without an answer and saves that as "later"', async () => {
    await press(button(document.body, 'Add without an answer'));

    const change = http.expectOne(`${FILE}/draft`);

    expect(change.request.body.changes).toEqual({ which_project: 'later' });
    change.flush(detail());
  });

  it('opens only for a file with an open question', () => {
    expect(viewFor(detail())).toBe('question');
    expect(viewFor({ ...detail(), next_question: null })).toBe('review');
  });
});
