import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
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
      expect.stringContaining('A new model'),
    ]);
    expect(getComputedStyle(radios()[2]).display).toBe('none');

    radios()[0].querySelector('input')!.click();
    await settle();

    const request = http.expectOne('/api/v1/imports/model-drafts/d1');

    request.flush(draftOf({ version: 2, draft: request.request.body.changes }));
    await settle();

    expect(radios()).toHaveLength(3);
    expect(radios()[0].querySelector('input')!.checked).toBe(true);
  });
});
