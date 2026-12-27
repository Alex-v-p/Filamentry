import { HttpTestingController } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import { answer, press, setUpOrganise } from '../../library/select/organise-testing';
import { EstimatesPage } from './estimates-page';

const FILE = '/api/v1/imports/files/one';

const DETAIL = {
  id: 'one',
  version: 1,
  status: 'needs_you',
  draft: { estimates: [{ plate: 'new:1', channels: [], not_used: [2], duration_s: null }] },
  review: { plates: [], questions: [], problem_code: 'plate_gone' },
};

describe('EstimatesPage', () => {
  let http: HttpTestingController;

  beforeEach(async () => {
    http = await setUpOrganise();

    const fixture = TestBed.createComponent(EstimatesPage);

    fixture.componentRef.setInput('importId', 'one');
    await settle();
    await answer(http, FILE, DETAIL);
  });

  afterEach(() => cleanUpPage());

  it('clears estimates for a plate that the file no longer has', async () => {
    await press('Remove these estimates');

    expect(http.expectOne(`${FILE}/draft`).request.body.changes).toEqual({ estimates: [] });
  });
});
