import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { EarlierPrints } from './earlier-prints';
import type { PrintData } from './page-types';

const PRINT = {
  id: 'print-1',
  label: 'Test clip',
  contents: [],
  ended_by: '2026-01-15T18:30:00Z',
} as unknown as PrintData;

describe('earlier prints', () => {
  it('says "Unknown" for the spool and the grams of a print that the list doesn’t have', async () => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });

    const fixture = TestBed.createComponent(EarlierPrints);

    fixture.componentRef.setInput('prints', [PRINT]);
    await fixture.whenStable();

    const cells = () =>
      [...(fixture.nativeElement as HTMLElement).querySelectorAll('td')].map((cell) =>
        cell.textContent.trim(),
      );

    expect(cells().slice(2, 4)).toEqual(['', '']);

    TestBed.inject(HttpTestingController)
      .expectOne((request) => request.url === '/api/v1/printer/prints')
      .flush({ items: [], total: 0, limit: 100, offset: 0 });
    await fixture.whenStable();

    expect(cells().slice(2, 4)).toEqual(['Unknown', 'Unknown']);
  });
});
