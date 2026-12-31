import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { EndedFacts } from './ended-facts';
import type { PrintData, StretchData } from './page-types';
import type { HeadlineState } from './print-headline';

const PRINT = {
  id: 'print-1',
  contents: [],
  started_at: '2026-01-15T18:00:00Z',
  ended_by: '2026-01-15T18:30:00Z',
  ended_after: '2026-01-15T18:29:00Z',
  end_seen: true,
} as unknown as PrintData;

function show(state: HeadlineState, stretches: readonly StretchData[] | null): HTMLElement {
  TestBed.configureTestingModule({ providers: [provideRouter([])] });

  const fixture = TestBed.createComponent(EndedFacts);

  fixture.componentRef.setInput('print', PRINT);
  fixture.componentRef.setInput('state', state);
  fixture.componentRef.setInput('stretches', stretches);
  fixture.detectChanges();

  return fixture.nativeElement as HTMLElement;
}

function fact(element: HTMLElement, name: string): string | undefined {
  const term = [...element.querySelectorAll('dt')].find((one) => one.textContent === name);

  return term?.nextElementSibling?.textContent.trim();
}

describe('the facts of an ended print', () => {
  it('says that the printer reported it only when it did', () => {
    expect(show('ended_unknown', []).querySelector('app-status')).toBeNull();

    TestBed.resetTestingModule();
    expect(show('failed', []).querySelector('.st.bad')).not.toBeNull();

    TestBed.resetTestingModule();
    expect(show('finished', []).querySelector('.st.ok')).not.toBeNull();
  });

  it('doesn’t look fully observed when the timeline couldn’t be loaded', () => {
    expect(fact(show('finished', null), 'Not seen')).toBe('Unknown');

    TestBed.resetTestingModule();
    expect(fact(show('finished', []), 'Not seen')).toBeUndefined();
  });

  it('takes the error code from what this print itself had', () => {
    const stretch = {
      kind: 'error_code',
      began_at: '2026-01-15T18:20:00Z',
      ended_at: '2026-01-15T18:30:00Z',
      values: { code: '1234' },
    } as unknown as StretchData;

    expect(fact(show('failed', [stretch]), 'Error code')).toBe('1234');
  });
});
