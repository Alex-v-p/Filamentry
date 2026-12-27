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
  type,
} from '../../library/select/organise-testing';
import { LinkPage } from './link-page';

const CHECK = '/api/v1/library/links/check';

describe('LinkPage', () => {
  let http: HttpTestingController;
  let lookUps: FakeLookUps;

  beforeEach(async () => {
    sessionStorage.clear();
    const saving = fakeSaving();

    lookUps = saving.lookUps;
    http = await setUpOrganise(saving.providers);
    vi.spyOn(TestBed.inject(Router), 'navigateByUrl').mockResolvedValue(true);

    const fixture = TestBed.createComponent(LinkPage);

    document.querySelector('main')!.append(fixture.nativeElement);
    await settle();
  });

  afterEach(() => {
    cleanUpPage();
    forgetKeptSaves();
  });

  async function typeAddress(address: string, matches: unknown[] = []): Promise<void> {
    await type('input[inputmode="url"]', address);
    document.querySelector('input[inputmode="url"]')!.dispatchEvent(new Event('blur'));
    await answer(http, CHECK, { matches });
  }

  it('saves the link as a model and never opens the address', async () => {
    await typeAddress('example.invalid/headset-stand');
    await press('Save link');

    const request = http.expectOne('/api/v1/library/models');

    expect(request.request.body).toMatchObject({
      name: 'Headset stand',
      source_url: 'https://example.invalid/headset-stand',
    });
    request.flush({ model_id: 'model', part_id: 'part', same_link: [] });
    await settle();

    expect(TestBed.inject(Router).navigateByUrl).toHaveBeenCalledWith('/models/model');
    http.verify();
  });

  it('warns about a known link and can still save it', async () => {
    await typeAddress('https://example.invalid/guard', [
      { model_id: 'fan', model_name: 'Fan guard' },
    ]);

    expect(document.body.textContent).toContain('Fan guard has this link already');

    await press('Save it again anyway');

    http.expectOne('/api/v1/library/models');
  });

  it('waits for the check when Save is pressed before its answer', async () => {
    await type('input[inputmode="url"]', 'https://example.invalid/guard');
    document.querySelector('input[inputmode="url"]')!.dispatchEvent(new Event('blur'));
    await press('Save link');
    http.expectNone('/api/v1/library/models');

    await answer(http, CHECK, { matches: [{ model_id: 'fan', model_name: 'Fan guard' }] });

    expect(document.body.textContent).toContain('Fan guard has this link already');
    http.expectNone('/api/v1/library/models');
  });

  it('looks a save without an answer up by its key instead of calling it unsaved', async () => {
    await typeAddress('https://example.invalid/guard');
    await press('Save link');
    await loseAnswer(http, '/api/v1/library/models');

    expect(document.body.textContent).toContain('No answer. It may have worked.');
    expect(document.body.textContent).not.toContain('isn’t saved');

    lookUps.answer = { state: 'done', result: { model_id: 'model' }, problem: null };
    await press('Check again');

    expect(TestBed.inject(Router).navigateByUrl).toHaveBeenCalledWith('/models/model');
  });
});
