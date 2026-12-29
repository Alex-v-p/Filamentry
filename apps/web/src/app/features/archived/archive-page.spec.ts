import { HttpTestingController } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';

import { cleanUpPage, settle } from '../../shared/ui/surface/surface-testing';
import { model } from '../library/data/library-testing';
import {
  answer,
  bulkAnswer,
  button,
  dialogText,
  press,
  setUpOrganise,
  toastText,
} from '../library/select/organise-testing';
import { ArchivePage } from './archive-page';

const LIST = '/api/v1/library/models';

const archived = (id: string, day: string) =>
  model({ id, name: id, archived_at: `2026-01-${day}T10:00:00Z` });

const preview = {
  model_id: 'clip',
  model_name: 'clip',
  tags: 2,
  revisions: 1,
  prints: 1,
  files_deleted: [{ name: 'clip-draft.step', size_bytes: 412_000 }],
  files_kept: [{ name: 'clip-a.stl', used_by: ['sleeve'] }],
  is_in_watched_folder: false,
};

describe('ArchivePage', () => {
  let http: HttpTestingController;
  let fixture: ComponentFixture<ArchivePage>;

  beforeEach(async () => {
    sessionStorage.clear();
    http = await setUpOrganise();
    fixture = TestBed.createComponent(ArchivePage);
    document.querySelector('main')!.append(fixture.nativeElement);

    await answer(http, LIST, {
      items: [archived('nut', '02'), archived('clip', '09')],
      total: 2,
      limit: 200,
      offset: 0,
      search: null,
    });
  });

  afterEach(cleanUpPage);

  const names = () =>
    [...fixture.nativeElement.querySelectorAll('tbody a')].map((link) =>
      (link as HTMLElement).textContent?.trim(),
    );

  async function openDelete(refusal: { code: string; detail: string } | null): Promise<void> {
    (fixture.nativeElement as HTMLElement)
      .querySelector<HTMLElement>('[aria-label="More for clip"]')!
      .click();
    await settle();
    await press('Delete for good');
    await answer(http, '/api/v1/catalogue/models/clip/deletion', { preview, refusal });
  }

  it('lists the newest archived first', () => {
    expect(names()).toEqual(['clip', 'nut']);
  });

  it('puts a model back', async () => {
    (fixture.nativeElement as HTMLElement)
      .querySelector<HTMLElement>('[aria-label="Put back nut"]')!
      .click();
    await settle();

    const request = http.expectOne('/api/v1/catalogue/archive');

    expect(request.request.body).toEqual({ model_ids: ['nut'], archived: false });
    request.flush(bulkAnswer([{ id: 'nut' }]));
    await settle();

    expect(toastText()).toContain('nut is back in the library');
  });

  it('takes the message of a refused "Put back" away once it worked', async () => {
    const putBack = async (answered: object) => {
      (fixture.nativeElement as HTMLElement)
        .querySelector<HTMLElement>('[aria-label="Put back nut"]')!
        .click();
      await settle();
      http.expectOne('/api/v1/catalogue/archive').flush(answered);
      await settle();
    };

    await putBack(bulkAnswer([{ id: 'nut', refusal: 'printing_now' }]));
    expect(toastText()).toContain('Filamentry couldn’t save this one');

    // The list is read again after the refusal.
    await answer(http, LIST, {
      items: [archived('nut', '02'), archived('clip', '09')],
      total: 2,
      limit: 200,
      offset: 0,
      search: null,
    });

    await putBack(bulkAnswer([{ id: 'nut' }]));

    expect(toastText()).not.toContain('Filamentry couldn’t save this one');
    expect(toastText()).toContain('nut is back in the library');
  });

  it('says why a model that is printing cannot be deleted, without asking to delete', async () => {
    await openDelete({ code: 'printing_now', detail: 'It’s printing now.' });

    expect(dialogText()).toContain('clip can’t be deleted yet');
    expect(() => button('Delete for good')).toThrow();
  });

  it('offers the way to the plan when the plan stands in the way', async () => {
    await openDelete({ code: 'planned', detail: 'It’s in your plan. Take it out first.' });

    expect(dialogText()).toContain('Take it out first');
    expect(dialogText()).toContain('Open plan');
  });

  it('shows what the server lists and deletes only after the question', async () => {
    await openDelete(null);

    for (const line of ['clip-draft.step, 412 kB', 'clip-a.stl, because sleeve uses it too']) {
      expect(dialogText()).toContain(line);
    }

    http.expectNone('/api/v1/catalogue/models/clip');
    await press('Delete for good');

    const request = http.expectOne('/api/v1/catalogue/models/clip');

    expect(request.request.method).toBe('DELETE');
    expect(request.request.headers.get('Idempotency-Key')).toBeTruthy();
  });

  it('keeps the confirmation open after a disk refusal and links to Storage', async () => {
    await openDelete(null);
    await press('Delete for good');
    await answer(
      http,
      '/api/v1/catalogue/models/clip',
      {
        code: 'disk_full',
        detail: 'The disk is full.',
        about_key: true,
      },
      409,
    );

    expect(dialogText()).toContain('The disk is full.');
    expect(
      document.querySelector('app-delete-for-good app-submit-summary a')?.getAttribute('href'),
    ).toBe('/storage');
    expect(names()).toContain('clip');
  });
});
