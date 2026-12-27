import { HttpTestingController } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { Router } from '@angular/router';

import { PendingSaves } from '../../../core/saves/pending-saves';
import {
  fakeSaving,
  forgetKeptSaves,
  problemBody,
  type FakeLookUps,
} from '../../../core/saves/save-testing';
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
  let fixture: ComponentFixture<LinkPage>;

  beforeEach(async () => {
    sessionStorage.clear();
    const saving = fakeSaving();

    lookUps = saving.lookUps;
    http = await setUpOrganise(saving.providers);
    vi.spyOn(TestBed.inject(Router), 'navigateByUrl').mockResolvedValue(true);

    fixture = TestBed.createComponent(LinkPage);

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

  it('keeps the link when the page is left and the save is refused later', async () => {
    await typeAddress('https://example.invalid/guard');
    await press('Save link');
    await loseAnswer(http, '/api/v1/library/models');
    fixture.destroy();

    lookUps.answer = {
      state: 'refused',
      result: null,
      problem: problemBody('disk_full', 507, 'The disk is full.'),
    };
    await TestBed.inject(PendingSaves).lookUpNow();
    await settle();

    const [thing] = TestBed.inject(PendingSaves).unsaved();

    expect(thing.name).toBe('the link to Guard');

    thing.reopen();
    expect(TestBed.inject(Router).navigateByUrl).toHaveBeenCalledWith('/add/link');

    const again = TestBed.createComponent(LinkPage);

    document.querySelector('main')!.append(again.nativeElement);
    await settle();

    const address = again.nativeElement.querySelector('input[inputmode="url"]');

    expect(address.value).toBe('https://example.invalid/guard');
    expect(again.nativeElement.textContent).toContain('The link isn’t saved. The disk is full.');
  });
});
