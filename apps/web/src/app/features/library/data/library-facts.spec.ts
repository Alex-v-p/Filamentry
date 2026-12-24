import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import { Connection } from '../../../core/shell/connection';
import { DEVICE_STORAGE } from './device-storage';
import { LibraryFacts } from './library-facts';
import { memoryStorage } from './library-testing';

describe('the facts of a tile', () => {
  it('count as not loaded once the server can’t be reached, instead of loading on', () => {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: DEVICE_STORAGE, useValue: memoryStorage().storage },
      ],
    });

    const facts = TestBed.inject(LibraryFacts).of(signal('model-1'));
    const connection = TestBed.inject(Connection);

    expect(facts().state).toBe('loading');

    connection.missed();
    connection.missed();

    expect(facts().state).toBe('failed');
  });
});
