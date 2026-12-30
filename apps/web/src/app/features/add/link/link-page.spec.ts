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

const MODELS = '/api/v1/library/models';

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

  async function typeAddress(address: string): Promise<void> {
    await type('input[inputmode="url"]', address);
  }

  it('keeps Enter inside the tag form and saves a pending tag with the link', async () => {
    await typeAddress('example.invalid');
    await type('app-tag-picker input', 'case');
    const field = fixture.nativeElement.querySelector('app-tag-picker input');
    field.dispatchEvent(
      new KeyboardEvent('keydown', { bubbles: true, cancelable: true, key: 'Enter' }),
    );
    await settle();
    http.expectNone(MODELS);
    await press('Save');
    expect(http.expectOne(MODELS).request.body.tags).toEqual(['case']);
  });

  it('saves in one tap after opening the link form and pasting', async () => {
    await typeAddress('example.invalid');

    expect(fixture.nativeElement.querySelector('details').open).toBe(false);
    await press('Save');

    const request = http.expectOne(MODELS);
    expect(request.request.body).toMatchObject({
      name: null,
      source_url: 'https://example.invalid',
      keep_separate: false,
    });
    request.flush({ model_id: 'model', part_id: 'part', model_name: 'example.invalid' });
    await settle();

    expect(TestBed.inject(Router).navigateByUrl).toHaveBeenCalledWith('/models/model');
    http.verify();
  });

  it('opens the existing link or saves an explicit second copy', async () => {
    await typeAddress('https://example.invalid/guard');
    await press('Save');
    await answer(http, MODELS, {
      model_id: 'fan',
      part_id: 'part',
      model_name: 'Fan guard',
      already_saved: true,
    });

    expect(document.body.textContent).toContain('Already saved as Fan guard');
    expect(fixture.nativeElement.querySelector('a[href="/models/fan"]')).not.toBeNull();

    await press('Save another copy');
    expect(http.expectOne(MODELS).request.body.keep_separate).toBe(true);
  });

  it('explains a missing address at its field and at Save', async () => {
    await press('Save');
    const host: HTMLElement = fixture.nativeElement;
    const address = host.querySelector('input[inputmode="url"]')!;
    const summary = host.querySelector('app-submit-summary')!;
    const reason = 'Paste the web address first.';

    expect(address.getAttribute('aria-invalid')).toBe('true');
    expect(document.activeElement).toBe(address);
    expect(document.getElementById(address.getAttribute('aria-describedby')!)?.textContent).toBe(
      reason,
    );
    expect(summary.querySelector('.note button')?.textContent?.trim()).toBe(reason);
    expect(summary.querySelector('[aria-live="polite"]')?.textContent).toBe(`Attempt 1. ${reason}`);
    http.expectNone(MODELS);
  });

  it('looks a save without an answer up by its key instead of calling it unsaved', async () => {
    await typeAddress('https://example.invalid/guard');
    await press('Save');
    await loseAnswer(http, '/api/v1/library/models');

    expect(document.body.textContent).toContain('No answer yet. It may have worked.');
    expect(document.body.textContent).not.toContain('isn’t saved');

    lookUps.answer = { state: 'done', result: { model_id: 'model' }, problem: null };
    await press('Check again');

    expect(TestBed.inject(Router).navigateByUrl).toHaveBeenCalledWith('/models/model');
  });

  it('reopens typed details when a late answer finds an existing link', async () => {
    await typeAddress('https://example.invalid/guard/');
    await type('textarea', 'Allow space behind the guard.');
    await press('Save');
    await loseAnswer(http, MODELS);
    fixture.destroy();

    lookUps.answer = {
      state: 'done',
      result: { model_id: 'existing', model_name: 'Guard', already_saved: true },
      problem: null,
    };
    const pending = TestBed.inject(PendingSaves);
    await pending.lookUpNow();
    await settle();

    const [draft] = pending.unsaved();
    expect(draft.name).toBe('the link to Guard');
    draft.reopen();
    expect(TestBed.inject(Router).navigateByUrl).toHaveBeenCalledWith('/add/link');

    const again = TestBed.createComponent(LinkPage);
    document.querySelector('main')!.append(again.nativeElement);
    await settle();

    expect(again.nativeElement.querySelector('textarea').value).toBe(
      'Allow space behind the guard.',
    );
    expect(
      again.nativeElement.querySelector('a[href="/models/existing"]')?.textContent?.trim(),
    ).toBe('Open');

    await press('Save another copy');
    const copy = http.expectOne(MODELS);
    expect(copy.request.body).toMatchObject({
      keep_separate: true,
      source_url: 'https://example.invalid/guard/',
      notes: 'Allow space behind the guard.',
    });
    copy.flush({ model_id: 'copy', model_name: 'Guard' });
    await settle();
  });

  it('keeps the link when the page is left and the save is refused later', async () => {
    await typeAddress('https://example.invalid/guard');
    await press('Save');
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
    expect(again.nativeElement.textContent).toContain('The disk is full.');
  });
});
