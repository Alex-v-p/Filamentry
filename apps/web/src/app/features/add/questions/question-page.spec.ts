import { HttpTestingController } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';

import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import { answer, press, setUpOrganise } from '../../library/select/organise-testing';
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
    goes_with: [],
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

const CHOICE = {
  kind: 'plate',
  model_id: 'm1',
  model_name: 'Sleeve',
  plate_id: 'p4',
  plate_number: '4',
};

const PLATE_4 = {
  kind: 'plate',
  model_id: 'm1',
  plate_id: 'p4',
  contents: [],
};

const PLATE_7 = { ...PLATE_4, plate_id: 'p7' };

/** A detail with these fields changed, and these in its review. */
function made(changes: object, review: object): ImportDetail {
  const before = detail();

  return { ...before, ...changes, review: { ...before.review, ...review } } as ImportDetail;
}

/** A file whose place is asked, with plate 4 suggested. */
function withPlace(changes: object = {}, question: object = {}): ImportDetail {
  const place = {
    ...PROJECT_QUESTION,
    code: 'which_plate',
    is_required: true,
    suggested: PLATE_4,
    choices: [CHOICE, { ...CHOICE, plate_id: 'p7', plate_number: '7' }],
    ...question,
  };

  return made({ next_question: place, ...changes }, { questions: [place] });
}

describe('QuestionPage', () => {
  let http: HttpTestingController;
  let fixture: ComponentFixture<QuestionPage>;

  beforeEach(async () => {
    http = await setUpOrganise();
    fixture = TestBed.createComponent(QuestionPage);
    fixture.componentRef.setInput('importId', 'one');
    await settle();
    await answer(http, FILE, detail());
  });

  afterEach(() => cleanUpPage());

  it('offers to add without an answer and saves that as "later"', async () => {
    await press('Add without an answer');

    const change = http.expectOne(`${FILE}/draft`);

    expect(change.request.body.changes).toEqual({ which_project: 'later' });
    change.flush(detail());
  });

  it('opens only for a file with an open question', () => {
    expect(viewFor(detail())).toBe('question');
    expect(viewFor({ ...detail(), next_question: null })).toBe('review');
  });

  /** The answer of the next reload or change. */
  async function show(changed: ImportDetail): Promise<void> {
    fixture.componentInstance['store']()!.set(changed);
    await settle();
  }

  async function partsOfModel(): Promise<void> {
    await answer(http, '/api/v1/library/models/m1', {
      name: 'Sleeve',
      parts: [
        { id: 'front', name: 'Front' },
        { id: 'rear', name: 'Rear' },
      ],
    });
  }

  function radio(words: string): HTMLInputElement {
    const label = [...fixture.nativeElement.querySelectorAll('label')].find((one) =>
      one.textContent.includes(words),
    );

    return label.querySelector('input');
  }

  const text = (): string => fixture.nativeElement.textContent;

  it('adds to the suggested place after saving it, with the answers given under it', async () => {
    await show(withPlace({ draft: { tags: [], ticks: ['k'] } }));

    await press('Add to Sleeve');

    const change = http.expectOne(`${FILE}/draft`);

    expect(change.request.body.changes).toEqual({ belongs_to: PLATE_4, ticks: ['k'] });
    change.flush(
      made({ draft: { tags: [], belongs_to: PLATE_4 } }, { can_save: true, outcome_key: 'two' }),
    );
    await settle();

    const added = http.expectOne(`${FILE}/add`);

    expect(added.request.body.outcome_key).toBe('two');
  });

  it('keeps the place question after an answer, so that it can be changed', async () => {
    await show(withPlace());
    radio('Plate 7').click();
    await answer(
      http,
      `${FILE}/draft`,
      made(
        { draft: { tags: [], belongs_to: PLATE_7 }, next_question: null },
        { questions: [], can_save: true },
      ),
    );

    expect(radio('Plate 7').checked).toBe(true);
    expect(text()).toContain('Add to Sleeve');

    radio('Plate 4').click();
    await settle();

    expect(http.expectOne(`${FILE}/draft`).request.body.changes).toMatchObject({
      belongs_to: PLATE_4,
    });
  });

  it('offers a new plate and another model', async () => {
    await show(withPlace());

    expect(text()).toContain('A new plate of Sleeve');
    expect(text()).toContain('It belongs to another model');
  });

  it('offers a new revision beside "sliced again" for a close shape', async () => {
    const choice = { ...CHOICE, kind: 'revision', revision_id: 'r1', part_id: 'front' };

    await show(withPlace({}, { code: 'close_shape', choices: [choice], suggested: null }));

    expect(text()).toContain('A new revision of Sleeve');
  });

  it('goes to "Check and add" when a new model has nothing left to ask', async () => {
    let went = false;

    fixture.componentInstance.checkAsNew.subscribe(() => (went = true));
    await show(made({ next_question: null }, { questions: [], waiting_for: ['parts'] }));

    expect(went).toBe(true);
  });

  it('names the file of each new plate and keeps its question while contents miss', async () => {
    const files = [
      { import_id: 'one', sliced_plate: null, role: 'new_plate', contents: [] },
      { import_id: 'two', sliced_plate: null, role: 'new_plate', contents: [] },
    ];
    const rows = files.map((file) => ({
      import_id: file.import_id,
      file_name: `${file.import_id}.gcode`,
      sliced_plate: null,
      best_guess: null,
      reasons: [],
      answer: file,
    }));
    const question = { ...PROJECT_QUESTION, code: 'plate_per_file', files: rows };
    const draft = {
      tags: [],
      belongs_to: { kind: 'project', model_id: 'm1', contents: [] },
      files,
    };
    const goes = { goes_with: [{ id: 'two', file_name: 'two.gcode' }], draft };

    await show(made(goes, { questions: [question] }));
    await partsOfModel();
    await show(
      made(goes, { questions: [], waiting_for: ['answer'], problem_code: 'plate_contents_needed' }),
    );

    expect(text()).toContain('What is on the new plate? enclosure.3mf');
    expect(text()).toContain('What is on the new plate? two.gcode');
    expect(fixture.nativeElement.querySelector('app-plate-per-file')).not.toBeNull();
  });

  it('opens again for a new plate that still lacks its contents, so it can be finished', async () => {
    const files = [{ import_id: 'one', sliced_plate: null, role: 'new_plate', contents: [] }];
    const draft = {
      tags: [],
      belongs_to: { kind: 'project', model_id: 'm1', contents: [] },
      files,
    };
    const refused = made(
      { draft, next_question: null },
      { questions: [], waiting_for: ['answer'], problem_code: 'plate_contents_needed' },
    );

    expect(viewFor(refused)).toBe('question');

    fixture.destroy();
    fixture = TestBed.createComponent(QuestionPage);
    fixture.componentRef.setInput('importId', 'one');
    await settle();
    await answer(http, FILE, refused);
    await partsOfModel();

    expect(text()).toContain('What is on the new plate? enclosure.3mf');
    expect(text()).toContain('Say what is on the new plate.');

    await press('Choose the plates again');

    expect(http.expectOne(`${FILE}/draft`).request.body.changes).toEqual({ files: [] });
  });

  it('unticks and says so when the plate changed meanwhile', async () => {
    const tick = { ...PROJECT_QUESTION, code: 'tick_sliced_as_now', plates: ['k'] };

    await show(
      made(
        { draft: { tags: [], ticks: ['k'] } },
        { questions: [tick], ticks_cleared: true, can_save: true },
      ),
    );

    expect(radio('I sliced the plate').checked).toBe(false);
    expect(text()).toContain('changed meanwhile. Check the choices again.');
  });

  it('leaves for the review page when the file was added meanwhile', async () => {
    let closed = false;

    fixture.componentInstance.closed.subscribe(() => (closed = true));
    await show({ ...detail(), status: 'added', review: null, next_question: null });

    expect(closed).toBe(true);
  });
});
