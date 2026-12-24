import { HttpTestingController } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { cleanUpPage, find, openPanes, settle } from '../../../shared/ui/surface/surface-testing';
import { model } from '../data/library-testing';
import { TagDialog } from '../tags/tag-dialog';
import {
  answer,
  bulkAnswer,
  dialogText,
  press,
  setUpOrganise,
  toastText,
  type,
} from './organise-testing';

const TAGS = '/api/v1/library/bulk/tags';

const models = ['comb', 'hook', 'rail'].map((id) => model({ id, name: id }));

describe('changing the tags of several models', () => {
  let http: HttpTestingController;

  beforeEach(async () => {
    sessionStorage.clear();
    http = await setUpOrganise();
  });

  afterEach(cleanUpPage);

  async function openAndAdd(word: string): Promise<void> {
    TestBed.inject(TagDialog).open(
      models.map((one) => one.id),
      find('#opener'),
      models,
    );
    await answer(http, '/api/v1/library/tags', { tags: [], suggestions_waiting: 0 });
    await type('input[role=combobox]', word);
    await press('Save tags');
  }

  it('names the model that was not saved and tries only that one again', async () => {
    await openAndAdd('workshop');
    await answer(
      http,
      TAGS,
      bulkAnswer([{ id: 'comb' }, { id: 'hook' }, { id: 'rail', refusal: 'database_busy' }]),
    );

    expect(dialogText()).toContain('rail');
    expect(toastText()).toContain('2 models tagged');

    await press('Try again for 1');
    await settle();

    const second = http.expectOne(TAGS);

    expect(second.request.body).toEqual({ model_ids: ['rail'], add: ['workshop'], remove: [] });
  });

  it('claims no change when nothing changed', async () => {
    await openAndAdd('cable');
    await answer(
      http,
      TAGS,
      bulkAnswer(
        models.map((one) => ({ id: one.id })),
        0,
      ),
    );

    expect(toastText()).toBe('');
    expect(openPanes()).toHaveLength(0);
  });

  it('keeps the typed tag after the server refused to save', async () => {
    await openAndAdd('workshop');
    await answer(
      http,
      TAGS,
      { code: 'disk_full', detail: 'The server’s disk is full.', status: 507, about_key: true },
      507,
    );

    expect(dialogText()).toContain('isn’t saved');
    expect((find('input[role=combobox]') as HTMLInputElement).value).toBe('workshop');
  });
});
