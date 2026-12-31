import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { DemoData } from '../../settings/demo/demo-data';
import { FirstUse } from './first-use';

describe('the empty Library', () => {
  it('shows an empty state while the quick actions live above it', async () => {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([]),
        {
          provide: DemoData,
          useValue: { demo: signal(null), read: async () => null, isBusy: signal(false) },
        },
      ],
    });
    const fixture = TestBed.createComponent(FirstUse);
    await fixture.whenStable();

    const page = fixture.nativeElement as HTMLElement;
    expect(page.textContent).toContain('No models yet');
    expect(page.querySelectorAll('a, button')).toHaveLength(0);
  });
});
