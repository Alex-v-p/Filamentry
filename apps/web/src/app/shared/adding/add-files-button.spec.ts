import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { provideRouter } from '@angular/router';
import { TestBed } from '@angular/core/testing';

import { fakeSaving } from '../../core/saves/save-testing';
import { UploadTransfers } from './upload-transfers';
import { Connection } from '../../core/shell/connection';
import { QuickUploads } from '../../core/uploads/quick-uploads';
import { AddFilesButton } from './add-files-button';

describe('Add files', () => {
  it.each([1, 101, 300])('enqueues %i selected files after one app tap', async (count) => {
    const add = vi.fn();
    TestBed.configureTestingModule({
      providers: [
        { provide: QuickUploads, useValue: { add } },
        { provide: Connection, useValue: { isOffline: () => false } },
      ],
    });
    const fixture = TestBed.createComponent(AddFilesButton);
    fixture.detectChanges();

    const picker = fixture.nativeElement.querySelector('input') as HTMLInputElement;
    const nativePicker = vi.spyOn(picker, 'click');
    const files = Array.from(
      { length: count },
      (_, index) => new File(['test'], `note-${index}.txt`),
    );

    fixture.nativeElement.querySelector('button').click();
    expect(nativePicker).toHaveBeenCalledTimes(1);

    // Native picker work is outside the app tap count.
    Object.defineProperty(picker, 'files', { value: files });
    picker.dispatchEvent(new Event('change'));
    await fixture.whenStable();

    expect(add).toHaveBeenCalledExactlyOnceWith(files);
  });

  it('scene 10 accounts for 300 selections after one tap and keeps transferring after navigation', async () => {
    sessionStorage.clear();
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([]),
        ...fakeSaving().providers,
      ],
    });
    const http = TestBed.inject(HttpTestingController);
    const start = TestBed.createComponent(AddFilesButton);
    start.detectChanges();
    const picker = start.nativeElement.querySelector('input') as HTMLInputElement;
    const picked = vi.spyOn(picker, 'click');
    const files = Array.from(
      { length: 300 },
      (_, i) => new File(i === 0 ? [] : ['solid'], `clip-${i}.stl`),
    );
    Object.defineProperty(files[299], 'size', { value: 2 ** 31 });
    start.nativeElement.querySelector('button').click();
    expect(picked).toHaveBeenCalledOnce();
    Object.defineProperty(picker, 'files', { value: files });
    picker.dispatchEvent(new Event('change'));
    start.destroy();
    const transfers = TestBed.createComponent(UploadTransfers);
    transfers.detectChanges();
    expect(transfers.nativeElement.textContent).toContain('0 of 300');
    const upload = '/api/v1/imports/uploads/files';
    const ids = new Set<string>();
    for (let i = 0; i < 300; i++) {
      const request = http.expectOne(upload);
      const form: FormData = request.request.body;
      const id = String(form.get('item_id'));
      ids.add(id);
      expect(form.get('expected_count')).toBe('300');
      const reason = i === 0 ? 'The file is empty.' : i === 299 ? 'The file is too large.' : null;
      request.flush({ id, stored: !reason, reason, status: reason ? 'turned_down' : 'stored' });
    }
    TestBed.tick();
    await Promise.resolve();
    const finish = http.expectOne((r) => r.url.endsWith('/finish'));
    expect(ids.size).toBe(300);
    expect(finish.request.body.item_ids).toEqual([...ids]);
    finish.flush({
      saved: 298,
      refused: 2,
      pending: 0,
      review: 0,
      basis: 'finished',
      finished: true,
      undone: false,
    });
    await transfers.whenStable();
    transfers.detectChanges();
    const text = transfers.nativeElement.textContent.replace(/\s+/g, ' ');
    expect(text).toContain('298 files saved');
    expect(text).toContain('2 couldn’t be added');
    expect(text).toContain('clip-0.stl · The file is empty.');
    expect(text).toContain('clip-299.stl · The file is too large.');
    await vi.waitFor(() => {
      transfers.detectChanges();
      expect(transfers.nativeElement.textContent).toContain('Review later');
    });
    const buttons = Array.from<HTMLButtonElement>(
      transfers.nativeElement.querySelectorAll('button'),
    );
    buttons.find((button) => button.textContent.includes('Review later'))!.click();
    transfers.detectChanges();
    expect(transfers.nativeElement.querySelector('[aria-label="File transfer"]')).toBeNull();
    http.verify();
    sessionStorage.clear();
  });

  it('explains why Add files cannot open while offline', async () => {
    TestBed.configureTestingModule({
      providers: [
        { provide: QuickUploads, useValue: { add: vi.fn() } },
        { provide: Connection, useValue: { isOffline: () => true } },
      ],
    });
    const fixture = TestBed.createComponent(AddFilesButton);
    fixture.detectChanges();

    const picker = vi.spyOn(fixture.nativeElement.querySelector('input'), 'click');
    fixture.nativeElement.querySelector('button').click();
    await fixture.whenStable();

    expect(picker).not.toHaveBeenCalled();
    expect(fixture.nativeElement.textContent).toContain('Connect to Filamentry to add files.');
  });
});
