import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { forgetKeptSaves } from '../../../core/saves/save-testing';
import { Toasts } from '../../../shared/ui/toast';
import { field, openStore, pageOf, press, settle, type } from '../testing/model-testing';
import type { FileRow } from './file-actions';
import { openFileDialog } from './file-dialogs';

const FILE_URL = '/api/v1/imports/models/m1/files/f1';

async function openFile(move = false) {
  const opened = await openStore(pageOf(), undefined, [provideRouter([])]);
  const file = { id: 'f1', name: 'sleeve.3mf', revision_id: 'a' } as FileRow;
  const revisions = move ? [{ id: 'b', label: 'b' }] : [];

  openFileDialog(opened.surfaces, { modelId: 'm1', file, revisions }, document.body);
  await settle();
  return opened;
}

describe('file changes', () => {
  afterEach(() => {
    forgetKeptSaves();
    document.body.replaceChildren();
  });

  it('explains a missing destination on the first tap and keeps the move to two taps', async () => {
    const { element, http, request } = await openFile(true);
    const toast = vi.spyOn(TestBed.inject(Toasts), 'success');
    const radio = element().querySelector<HTMLInputElement>('input[type="radio"]')!;

    await press(element(), 'Move');
    expect(element().querySelector('app-submit-summary')?.textContent).toContain(
      'Choose a revision to move the file to.',
    );
    expect(radio.getAttribute('aria-invalid')).toBe('true');
    expect(document.activeElement).toBe(radio);
    http.expectNone(`${FILE_URL}/revision`);

    radio.click();
    await settle();
    await press(element(), 'Move');
    const moved = request(`${FILE_URL}/revision`, 'PUT');
    expect(moved.request.body).toEqual({ revision_id: 'b' });
    moved.flush({ model_file_id: 'f1', event_id: 'moved', asks_plate: false, plates: [] });
    await settle();

    const action = toast.mock.calls.at(-1)?.[1]?.action;
    expect(action?.label).toBe('Undo');
    action?.run();
    request('/api/v1/imports/figure-events/moved/undo', 'POST');
  });

  it('keeps the typed name and focuses it after a bad rename', async () => {
    const { element, request } = await openFile();

    await type(element(), 'File name', 'sleeve.stl');
    await press(element(), 'Rename');
    request(`${FILE_URL}/name`, 'PUT').flush(
      {
        code: 'invalid_input',
        detail: 'Keep the .3mf ending.',
        context: {
          issues: [
            {
              code: 'file_extension',
              field: 'name',
              kind: 'error',
              message: 'Keep the .3mf ending.',
            },
          ],
        },
        about_key: true,
      },
      { status: 422, statusText: 'Unprocessable Entity' },
    );
    await settle();

    const input = field(element(), 'File name');
    expect(input.value).toBe('sleeve.stl');
    expect(input.getAttribute('aria-invalid')).toBe('true');
    expect(document.activeElement).toBe(input);
    expect(element().querySelector('app-submit-summary')?.textContent).toContain(
      'Keep the .3mf ending.',
    );
  });

  it('closes an unchanged rename with one tap and no write', async () => {
    const { element, http, isOpen } = await openFile();

    await press(element(), 'Rename');
    expect(isOpen()).toBe(false);
    http.expectNone(`${FILE_URL}/name`);
  });

  it('keeps a rename after a full disk refusal and offers the storage page', async () => {
    const { element, request } = await openFile();

    await type(element(), 'File name', 'sleeve-v2.3mf');
    await press(element(), 'Rename');
    request(`${FILE_URL}/name`, 'PUT').flush(
      { code: 'disk_full', detail: 'The disk is full.', about_key: true },
      { status: 409, statusText: 'Conflict' },
    );
    await settle();

    expect(field(element(), 'File name').value).toBe('sleeve-v2.3mf');
    expect(element().querySelector('app-submit-summary a')?.getAttribute('href')).toBe('/storage');
  });
});
