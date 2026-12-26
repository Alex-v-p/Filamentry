import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { Connection, OFFLINE_REASON_ID } from '../../../core/shell/connection';
import { DEVICE_STORAGE } from '../data/device-storage';
import { memoryStorage, model } from '../data/library-testing';
import { ModelActions } from '../tiles/model-actions';
import { LargeMatch } from './large-match';

describe('one large match', () => {
  it('says why the star can’t be pressed without a connection, and does nothing', async () => {
    const setFavourite = vi.fn();

    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([]),
        { provide: DEVICE_STORAGE, useValue: memoryStorage(null).storage },
        { provide: Connection, useValue: { isOffline: signal(true), restored: signal(0) } },
        { provide: ModelActions, useValue: { setFavourite } },
      ],
    });

    const fixture = TestBed.createComponent(LargeMatch);

    fixture.componentRef.setInput('model', model());
    await fixture.whenStable();

    const star = (fixture.nativeElement as HTMLElement).querySelector<HTMLElement>(
      '[aria-pressed]',
    )!;

    star.click();

    expect(star.getAttribute('aria-describedby')).toBe(OFFLINE_REASON_ID);
    expect(star.getAttribute('aria-disabled')).toBe('true');
    expect(setFavourite).not.toHaveBeenCalled();
  });
});
