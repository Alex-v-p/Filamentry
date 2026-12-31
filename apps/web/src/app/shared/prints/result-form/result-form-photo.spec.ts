import { TestBed } from '@angular/core/testing';
import { FakeSurfaces } from '../../ui/forms/fake-surfaces';
import type { TestRequest } from '@angular/common/http/testing';

import {
  answerPreviews,
  attempt,
  confirm,
  DRAFT_FORM,
  effect,
  element,
  facts,
  fixture,
  gramsField,
  http,
  open,
  openInDrawer,
  press,
  previews,
  saves,
  setUpResultForm,
  settle,
  type,
} from './result-form-testing';

const PHOTOS = '/api/v1/printer/uploads/print-photos';

setUpResultForm();

async function choosePhoto(
  photo = new File(['x'], 'clip.jpg', { type: 'image/jpeg' }),
  picker = element.querySelector<HTMLInputElement>('input[type=file]')!,
): Promise<TestRequest> {
  Object.defineProperty(picker, 'files', { value: [photo], configurable: true });
  picker.dispatchEvent(new Event('change'));
  await settle();

  return http.expectOne(PHOTOS);
}

it('keeps a HEIC upload when the picker has no MIME type for it', async () => {
  await open(confirm);

  const [phonePicker, filePicker] = element.querySelectorAll<HTMLInputElement>('input[type=file]');
  const openFilePicker = vi.spyOn(filePicker, 'click');
  const acceptedTypes = filePicker.accept.split(',');

  expect(phonePicker.accept).toBe('image/jpeg,image/png');
  expect(acceptedTypes).toContain('image/jpeg');
  expect(acceptedTypes).toContain('image/png');
  expect(acceptedTypes).toContain('image/heic');
  expect(acceptedTypes).toContain('image/heif');
  expect(acceptedTypes).toContain('.heic');
  expect(acceptedTypes).toContain('.heif');
  await press('Choose photo file');
  expect(openFilePicker).toHaveBeenCalledOnce();

  const photo = new File(['synthetic'], 'clip.HEIC');
  const upload = await choosePhoto(photo, filePicker);

  expect(upload.request.body.get('photo')).toEqual(photo);
  upload.flush({ id: 'photo' });
  await settle();

  expect(element.textContent).toContain('clip.HEIC');
});

it('saves what was checked when a photo is still uploading', async () => {
  await open(confirm);
  await type('9');
  await answerPreviews();

  const upload = await choosePhoto();

  await press('Primary action');
  expect(saves()).toEqual([]);

  gramsField().value = '';
  gramsField().dispatchEvent(new Event('input'));
  await settle();
  upload.flush({ id: 'photo' });
  await settle();
  await answerPreviews();

  const [save] = saves();

  expect(save.request.body).toMatchObject({
    lines: [{ grams: '9.00' }],
    photo: { upload_id: 'photo' },
  });
});

it('saves nothing when the photo doesn’t arrive', async () => {
  await open(confirm);

  const upload = await choosePhoto();

  await press('Primary action');
  upload.flush(
    { code: 'disk_full', detail: 'The disk is full.' },
    { status: 507, statusText: 'Insufficient Storage' },
  );
  await settle();

  expect(saves()).toEqual([]);
  expect(element.textContent).toContain('The disk is full.');
});

it('saves nothing after the form went away', async () => {
  await open(confirm);

  const upload = await choosePhoto();

  await press('Primary action');
  fixture.destroy();
  upload.flush({ id: 'photo' });
  await vi.advanceTimersByTimeAsync(20_000);

  expect(saves()).toEqual([]);
  // Nobody can attach it any more.
  http.expectOne(`${PHOTOS}/photo`);
});

it('keeps the photo of a save that may still go through', async () => {
  await open(confirm);
  (await choosePhoto()).flush({ id: 'photo' });
  await settle();
  await press('Primary action');
  await answerPreviews();
  expect(saves()).toHaveLength(1);
  await settle(16_000);
  await press('Close');
  fixture.destroy();

  http.expectNone(`${PHOTOS}/photo`);
});

it('keeps the photo when the form goes away while it saves', async () => {
  await open(confirm);
  (await choosePhoto()).flush({ id: 'photo' });
  await settle();
  await press('Primary action');
  await answerPreviews();

  const [save] = saves();

  fixture.destroy();
  save.flush({ ...attempt, owner_result: 'good', settlement_complete: true });
  await vi.advanceTimersByTimeAsync(20);

  http.expectNone(`${PHOTOS}/photo`);
});

it('deletes the photo of a form that was never saved', async () => {
  await open(confirm);
  (await choosePhoto()).flush({ id: 'photo' });
  await settle();
  fixture.destroy();

  http.expectOne(`${PHOTOS}/photo`);
});

it('keeps an upload going while "Still printing" hides its field', async () => {
  await open({ use: 'log', about: { name: 'Desk hook' } });

  const upload = await choosePhoto();

  await press('Still printing');
  upload.flush({ id: 'photo' });
  await settle();
  await press('Good');

  expect(element.textContent).toContain('clip.jpg');
});

it('deletes the photo with the changes that are discarded', async () => {
  await openInDrawer(confirm);
  (await choosePhoto()).flush({ id: 'photo' });
  await settle();
  await press('Later');
  await press('Discard changes');

  http.expectOne(`${PHOTOS}/photo`);
});

it('1 confirmation + 1 retry of the photo + 1 save never duplicates the print', async () => {
  await open(confirm);
  const upload = await choosePhoto();
  await press('Confirm good');
  upload.flush(
    { code: 'disk_full', detail: 'The disk is full.' },
    {
      status: 507,
      statusText: 'Insufficient Storage',
    },
  );
  await settle();
  expect(saves()).toHaveLength(0);
  await press('Retry photo');
  const retry = http.expectOne(PHOTOS);
  expect(retry.request.body.get('photo')).toEqual(upload.request.body.get('photo'));
  retry.flush({ id: 'retry' });
  await settle();
  await press('Confirm good');
  await answerPreviews();
  const written = saves();
  expect(written).toHaveLength(1);
  expect(written[0].request.body.photo.upload_id).toBe('retry');
});

it('asks before recording a start without the uploaded photo', async () => {
  await open({ use: 'log', about: { modelId: 'clip' } });
  (await choosePhoto()).flush({ id: 'photo' });
  await settle();
  await press('Started');
  const dialog = TestBed.inject(FakeSurfaces).current!;
  expect(dialog.element.textContent).toContain('photo');
  dialog.element.querySelector<HTMLElement>('[data-surface-focus]')!.click();
  await settle();
  expect(element.textContent).toContain('clip.jpg');
  http.expectNone(PHOTOS + '/photo');
  http.expectNone('/api/v1/printer/attempts');
});

it('can discard an unfinished upload without waiting for it or attaching it later', async () => {
  await open({ use: 'log', about: { modelId: 'clip' } });
  const upload = await choosePhoto();
  http.expectOne('/api/v1/library/models/clip').flush({ name: 'Clip', parts: [] });
  http.expectOne('/api/v1/imports/models/clip/plates').flush({ plates: [] });
  await settle();
  await press('Started');
  const dialog = TestBed.inject(FakeSurfaces).current!;
  expect(dialog.element.textContent).toContain('photo');
  [...dialog.element.querySelectorAll('button')]
    .find((b) => b.textContent.includes('Discard'))!
    .click();
  await settle();
  http.expectOne(DRAFT_FORM).flush(facts());
  await settle();
  previews('/api/v1/printer/attempts/preview').forEach((request) => request.flush(effect()));
  await settle();
  const start = http.expectOne('/api/v1/printer/attempts');
  expect(start.request.body.status).toBe('started');
  expect(start.request.body.photo).toBeUndefined();
  upload.flush({ id: 'late' });
  await settle();
  http.expectOne({ method: 'DELETE', url: PHOTOS + '/late' }).flush(null);
});
