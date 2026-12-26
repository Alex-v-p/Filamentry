import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { signal } from '@angular/core';
import { throwError } from 'rxjs';

import { Toasts } from '../../../shared/ui/toast';
import { LibraryStore } from '../data/library-store';
import { ImportProgress } from './import-progress';

describe('the progress of a folder import', () => {
  it('offers to try again when the new models don’t load', async () => {
    const showNewest = vi.fn(() => throwError(() => new Error('lost')));
    const error = vi.fn();

    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: Toasts, useValue: { error } },
        {
          provide: LibraryStore,
          useValue: {
            imports: signal('ended'),
            contents: signal({ counts: { all_models: 3 } }),
            list: { data: signal({ total: 1, waiting: 0 }) },
            isOffline: signal(false),
            contentsList: { reload: vi.fn() },
            showNewest,
          },
        },
      ],
    });

    const fixture = TestBed.createComponent(ImportProgress);

    fixture.componentRef.setInput('isWholeLibrary', true);

    await fixture.whenStable();
    (fixture.nativeElement as HTMLElement).querySelector('button')!.click();

    expect(error).toHaveBeenCalledWith('The new models didn’t load.', {
      action: { label: 'Try again', run: expect.any(Function) },
    });

    error.mock.calls[0][1].action.run();

    expect(showNewest).toHaveBeenCalledTimes(2);
  });
});
