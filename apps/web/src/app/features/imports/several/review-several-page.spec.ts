import { HttpTestingController } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { Router } from '@angular/router';

import { fakeSaving, forgetKeptSaves, type FakeLookUps } from '../../../core/saves/save-testing';
import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import {
  answer,
  loseAnswer,
  press,
  setUpOrganise,
  toastText,
} from '../../library/select/organise-testing';
import { ReviewSeveralPage } from './review-several-page';

const FILE = '/api/v1/imports/files/one';

const DETAIL = {
  id: 'one',
  version: 1,
  status: 'ready',
  file_name: 'knob.stl',
  next_question: null,
  draft: { tags: [] },
  filled_in: { name: 'Knob', collection: 'Incoming', suggested_tags: [] },
  review: { can_save: true, parts: [], outcome_key: 'outcome-1' },
};

describe('ReviewSeveralPage', () => {
  let http: HttpTestingController;
  let lookUps: FakeLookUps;

  beforeEach(async () => {
    const saving = fakeSaving();

    sessionStorage.clear();
    lookUps = saving.lookUps;
    http = await setUpOrganise(saving.providers);
    vi.spyOn(TestBed.inject(Router), 'navigateByUrl').mockResolvedValue(true);

    const fixture = TestBed.createComponent(ReviewSeveralPage);

    fixture.componentRef.setInput('ids', 'one');
    document.querySelector('main')!.append(fixture.nativeElement);
    await answer(http, FILE, DETAIL);
  });

  afterEach(() => {
    cleanUpPage();
    forgetKeptSaves();
  });

  it('counts a file as added when the look-up says that it was', async () => {
    await press('Add 1 model');
    await loseAnswer(http, `${FILE}/add`);
    await answer(http, FILE, { ...DETAIL, status: 'added' });

    expect(document.body.textContent).toContain('No answer about adding knob.stl.');
    expect(document.body.textContent).not.toContain('wasn’t added');

    lookUps.answer = { state: 'done', result: null, problem: null };
    document.dispatchEvent(new Event('visibilitychange'));
    await settle();

    expect(document.body.textContent).not.toContain('No answer about adding');
    expect(toastText()).toContain('1 model added to Incoming');
  });
});
