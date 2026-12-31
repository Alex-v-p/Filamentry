import { HttpTestingController } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { cleanUpPage, find, settle } from '../../../shared/ui/surface/surface-testing';
import { model } from '../data/library-testing';
import { answer, bulkAnswer, setUpOrganise, toastText } from '../select/organise-testing';
import { ModelActions } from './model-actions';

const ARCHIVE = '/api/v1/catalogue/archive';

describe('archiving from a tile', () => {
  let http: HttpTestingController;

  beforeEach(async () => {
    sessionStorage.clear();
    http = await setUpOrganise();
  });

  afterEach(cleanUpPage);

  async function archive(answered: object): Promise<void> {
    TestBed.inject(ModelActions).archive(model(), find('#opener'));
    await settle();
    await answer(http, ARCHIVE, answered);
  }

  it('takes the refusal away once the same model is archived after all', async () => {
    await archive(bulkAnswer([{ id: 'model-1', refusal: 'printing_now' }]));

    expect(toastText()).toContain('Filamentry couldn’t save this one');

    await archive(bulkAnswer([{ id: 'model-1' }]));

    expect(toastText()).not.toContain('Filamentry couldn’t save this one');
  });
});
