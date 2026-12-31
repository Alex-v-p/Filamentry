import { HttpTestingController } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { Router } from '@angular/router';

import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import { answer, press, setUpOrganise } from '../../library/select/organise-testing';
import { FolderPickerPage } from './folder-picker-page';

const FOLDERS = '/api/v1/imports/folders';

describe('Watch a folder', () => {
  let http: HttpTestingController;
  let fixture: ComponentFixture<FolderPickerPage>;

  beforeEach(async () => {
    http = await setUpOrganise();
    fixture = TestBed.createComponent(FolderPickerPage);
    document.querySelector('main')!.append(fixture.nativeElement);

    await answer(http, FOLDERS, [{ id: 'existing', path: 'Projects' }]);
    await answer(http, `${FOLDERS}/tree`, { has_location: true, entries: [] });
  });

  afterEach(cleanUpPage);

  it('starts watching the entire folder in two taps after opening the picker', async () => {
    vi.spyOn(TestBed.inject(Router), 'navigate').mockResolvedValue(true);

    await press('Entire model folder');
    await press('Watch and add files');

    const request = http.expectOne(FOLDERS);
    expect(request.request.body).toEqual({
      path: '.',
      include_root: true,
      automatic: true,
      interval: '10m',
      inner_folders: 'keep_both',
    });
    request.flush({ id: 'outer' });
    await settle();

    expect(TestBed.inject(Router).navigate).toHaveBeenCalledWith(['/folders', 'outer']);
  });

  it('explains why Watch cannot save and focuses the picker', async () => {
    await press('Watch and add files');
    const host: HTMLElement = fixture.nativeElement;
    const picker = host.querySelector('button[aria-pressed]')!;
    const summary = host.querySelector('app-submit-summary')!;
    const reason = 'Choose a folder first.';

    expect(picker.textContent?.trim()).toBe('Entire model folder');
    expect(document.activeElement).toBe(picker);
    expect(picker.getAttribute('aria-invalid')).toBe('true');
    expect(document.getElementById(picker.getAttribute('aria-describedby')!)?.textContent).toBe(
      reason,
    );
    expect(summary.querySelector('.note button')?.textContent?.trim()).toBe(reason);
    expect(summary.querySelector('[aria-live="polite"]')?.textContent).toBe(`Attempt 1. ${reason}`);
    http.expectNone(FOLDERS);
  });
});
