import { TestBed } from '@angular/core/testing';

import { Connection } from '../../core/shell/connection';
import { QuickUploads } from '../../core/uploads/quick-uploads';
import { AddFilesButton } from './add-files-button';

describe('Add files', () => {
  it.each([1, 101, 300])('enqueues %i selected files after one app tap', async (count) => {
    const add = vi.fn();
    TestBed.configureTestingModule({
      providers: [
        { provide: QuickUploads, useValue: { queue: { add } } },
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

  it('explains why Add files cannot open while offline', async () => {
    TestBed.configureTestingModule({
      providers: [
        { provide: QuickUploads, useValue: { queue: { add: vi.fn() } } },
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
