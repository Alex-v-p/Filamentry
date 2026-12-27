import { HttpTestingController } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { fakeSaving, forgetKeptSaves } from '../../../core/saves/save-testing';
import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import {
  answer,
  loseAnswer,
  press,
  setUpOrganise,
  toastText,
} from '../../library/select/organise-testing';
import { AllImportsPage } from './all-imports-page';

const FILES = '/api/v1/imports/files';

const LIST = {
  items: [
    {
      id: 'one',
      version: 1,
      status: 'ready',
      question: null,
      file_name: 'knob.stl',
      goes_with: [],
      size_bytes: 10,
      found: null,
      model_id: null,
      device: 'computer',
      folder_id: null,
      reason_code: null,
      created_at: '2026-01-15T10:00:00Z',
    },
  ],
  total: 1,
  limit: 50,
  offset: 0,
  counts: { all: 1, checking: 0, needs_you: 1, added: 0, turned_down: 0 },
  waiting: 0,
  checker_seen_at: null,
};

describe('AllImportsPage', () => {
  let http: HttpTestingController;

  beforeEach(async () => {
    sessionStorage.clear();
    http = await setUpOrganise(fakeSaving().providers);

    const fixture = TestBed.createComponent(AllImportsPage);

    document.querySelector('main')!.append(fixture.nativeElement);
    await answer(http, FILES, LIST);
  });

  afterEach(() => {
    cleanUpPage();
    forgetKeptSaves();
  });

  it('discards the ticked rows and offers Undo', async () => {
    (document.querySelector('[aria-label="Select knob.stl"]') as HTMLInputElement).click();
    await settle();
    await press('Discard');

    const request = http.expectOne(`${FILES}/discard`);

    expect(request.request.body).toEqual({ ids: ['one'] });
    request.flush({ ids: ['one'], undo_until: '2026-01-15T10:00:10Z' });
    await answer(http, FILES, { ...LIST, items: [], total: 0 });

    expect(toastText()).toContain('knob.stl was discarded');
  });

  it('doesn’t claim that nothing changed when there is no answer', async () => {
    (document.querySelector('[aria-label="Select knob.stl"]') as HTMLInputElement).click();
    await settle();
    await press('Discard');
    await loseAnswer(http, `${FILES}/discard`);

    expect(toastText()).toContain('No answer about discarding knob.stl. It may have worked.');
    expect(toastText()).not.toContain('Nothing was changed');
  });
});
