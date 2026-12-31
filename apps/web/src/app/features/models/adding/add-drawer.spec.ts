import { provideHttpClient } from '@angular/common/http';
import {
  HttpTestingController,
  TestRequest,
  provideHttpClientTesting,
} from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { afterEach, describe, expect, it } from 'vitest';

import { Surfaces } from '../../../shared/ui/surface';
import {
  cleanUpPage,
  find,
  settle,
  setUpSurfaces,
} from '../../../shared/ui/surface/surface-testing';
import { AddPurpose, openAddDrawer } from './add-drawer';

const FILE = {
  id: 'f1',
  name: 'sleeve.gcode',
  state: 'ready',
  problem_code: null,
  type: 'gcode',
  is_printable: true,
  same_as: null,
};

function draftOf(changes: object = {}) {
  return {
    id: 'd1',
    model_id: 'm1',
    version: 1,
    outcome_key: 'k1',
    draft: {},
    files: [FILE],
    questions: [],
    outcomes: [],
    revisions: [],
    can_save: true,
    waiting_for: [],
    ticks_cleared: false,
    ...changes,
  };
}

const PAGE = { parts: { parts: [] }, revisions: [{ id: 'r1', label: 'a' }] };

async function openWith(purpose: AddPurpose, draft: object) {
  TestBed.configureTestingModule({
    providers: [provideHttpClient(), provideHttpClientTesting()],
  });
  await setUpSurfaces();

  const http = TestBed.inject(HttpTestingController);

  openAddDrawer(TestBed.inject(Surfaces), {
    purpose,
    modelId: 'm1',
    revisionId: 'r1',
    files: [new File(['x'], 'sleeve.gcode')],
  });
  await settle();
  http.expectOne('/api/v1/catalogue/models/m1/page').flush(PAGE);
  http.expectOne('/api/v1/imports/model-drafts').flush(draftOf({ files: [] }));
  await settle();
  http.expectOne('/api/v1/imports/uploads/model-drafts/d1').flush(draft);
  await settle();
  http.expectOne('/api/v1/imports/model-drafts/d1').flush(draft);
  await settle();

  return http;
}

const shownPlace = () =>
  (find('select.input') as HTMLSelectElement).selectedOptions[0].textContent?.trim();

describe('the form that adds files to a model', () => {
  afterEach(cleanUpPage);

  it('says "New revision" when the server will add one, and asks about it', async () => {
    await openWith(
      'files',
      draftOf({
        revisions: [
          { part_name: null, label: 'b', is_new_part: false, is_in_use: true, in_use_label: 'b' },
        ],
      }),
    );

    expect(shownPlace()).toBe('New revision');
    expect(document.body.textContent).toContain('Use this one from now on');
  });

  it('keeps the question about the plate, offers a new plate and never a new model', async () => {
    const question = {
      code: 'which_plate',
      choices: [
        { kind: 'plate', model_id: 'm1', model_name: 'Rail', plate_id: 'p1', plate_number: '1' },
      ],
    };
    const http = await openWith('attach', draftOf({ questions: [question], can_save: false }));
    const radios = () => [...document.querySelectorAll<HTMLElement>('app-which-plate label.radio')];

    expect(radios().map((one) => one.textContent)).toEqual([
      expect.stringContaining('Plate 1 of Rail'),
      expect.stringContaining('A new plate of Rail'),
    ]);

    radios()[0].querySelector('input')!.click();
    await settle();

    const request = http.expectOne('/api/v1/imports/model-drafts/d1');

    request.flush(draftOf({ version: 2, draft: request.request.body.changes }));
    await settle();

    expect(radios()).toHaveLength(2);
    expect(radios()[0].querySelector('input')!.checked).toBe(true);
  });

  it('asks whether another shape is a new revision, with nothing chosen', async () => {
    const choice = {
      model_id: 'm1',
      model_name: 'Sleeve',
      revision_id: 'r1',
      revision_label: 'a',
    };
    const question = {
      code: 'close_shape',
      choices: [
        { ...choice, kind: 'new_revision' },
        { ...choice, kind: 'revision' },
      ],
    };
    const http = await openWith('files', draftOf({ questions: [question], can_save: false }));
    const radios = () => [...document.querySelectorAll<HTMLElement>('fieldset label.radio')];

    expect(radios().map((one) => one.textContent?.trim())).toEqual([
      'It’s a new revision',
      'Add it to revision a',
    ]);
    expect(document.querySelector('input[type="radio"]:checked')).toBeNull();

    radios()[1].querySelector('input')!.click();
    await settle();

    const request = http.expectOne('/api/v1/imports/model-drafts/d1');

    expect(request.request.body.changes.belongs_to).toMatchObject({
      kind: 'revision',
      revision_id: 'r1',
    });
  });

  const pressAdd = async () => {
    const add = [...document.querySelectorAll('button')].find(
      (button) => button.textContent?.trim() === 'Add',
    )!;

    add.click();
    await settle();
  };

  const lose = (request: TestRequest) => request.error(new ProgressEvent('error'), { status: 0 });

  it('looks up what was saved when the answer to "Add" is lost', async () => {
    const http = await openWith('files', draftOf());

    await pressAdd();
    lose(http.expectOne('/api/v1/imports/model-drafts/d1/save'));
    await settle();
    http
      .expectOne('/api/v1/imports/model-drafts/d1')
      .flush(draftOf({ version: 2, files: [{ ...FILE, state: 'added' }], can_save: false }));
    await settle();

    expect(document.body.textContent).toContain('Files added');
    expect(document.body.textContent).not.toContain('Nothing to add yet');
    http.expectNone('/api/v1/imports/model-drafts/d1');
  });

  it('says that it does not know, and sends the same key again', async () => {
    const http = await openWith('files', draftOf());

    await pressAdd();

    const first = http.expectOne('/api/v1/imports/model-drafts/d1/save');

    lose(first);
    await settle();
    lose(http.expectOne('/api/v1/imports/model-drafts/d1'));
    await settle();

    expect(document.body.textContent).toContain('It may have been added');

    await pressAdd();

    const second = http.expectOne('/api/v1/imports/model-drafts/d1/save');

    expect(second.request.headers.get('Idempotency-Key')).toBe(
      first.request.headers.get('Idempotency-Key'),
    );
  });
});
