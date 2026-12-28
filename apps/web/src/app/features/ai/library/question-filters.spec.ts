import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { ActivatedRoute, convertToParamMap, provideRouter } from '@angular/router';
import { BehaviorSubject } from 'rxjs';

import { Connection } from '../../../core/shell/connection';
import { LibraryAddress } from '../../library/data/library-address';
import { OpenFilters } from '../../library/filters/open-filters';
import { QuestionFilters } from './question-filters';

const RUN_ID = '46d4a591-1767-496d-a8d2-798157ab519d';

describe('the line about filters from a question', () => {
  function open() {
    const params = new BehaviorSubject(convertToParamMap({ question: RUN_ID, maxg: '50' }));
    const set = vi.fn().mockResolvedValue(true);
    const all = vi.fn();

    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([]),
        {
          provide: ActivatedRoute,
          useValue: { queryParamMap: params, snapshot: { queryParamMap: params.value } },
        },
        { provide: Connection, useValue: { isOffline: signal(false) } },
        { provide: LibraryAddress, useValue: { set, filters: () => ({ q: 'bracket' }) } },
        { provide: OpenFilters, useValue: { all } },
      ],
    });

    const fixture = TestBed.createComponent(QuestionFilters);
    fixture.componentRef.setInput('applied', [
      {
        id: 'maxg',
        name: 'Filament needed',
        values: ['Under 50 g'],
        isYesNo: false,
        cleared: { maxg: '' },
      },
    ]);
    fixture.detectChanges();

    const http = TestBed.inject(HttpTestingController);
    const page = fixture.nativeElement as HTMLElement;
    const run = () => http.expectOne(`/api/v1/ai/questions/${RUN_ID}`);
    const changed = () => {
      params.next(convertToParamMap({ maxg: '45' }));
      fixture.detectChanges();
    };

    return { fixture, page, run, changed, set, all };
  }

  it('marks a kept sample question and drops it when the run leaves the address', () => {
    const { fixture, page, run, changed, set, all } = open();

    run().flush({
      run_id: RUN_ID,
      question: 'small brackets for a balcony',
      sample: true,
      filters: {
        filters: [{ name: 'maxg', values: ['50'] }],
        taken_for: [{ word: 'small', filter: { name: 'maxg', values: ['50'] } }],
        unused_words: ['balcony'],
      },
    });
    fixture.detectChanges();

    expect(page.textContent).toContain('small brackets for a balcony');
    expect(page.textContent).toContain('I read “small” as Under 50 g.');
    expect(page.querySelector('app-sample-mark')).toBeTruthy();

    const buttons = [...page.querySelectorAll('button')];
    buttons.find((button) => button.textContent?.includes('Add filter'))?.click();
    expect(all).toHaveBeenCalledOnce();
    buttons.find((button) => button.textContent?.includes('Search for'))?.click();
    expect(set).toHaveBeenCalledWith({ q: 'bracket balcony' });

    changed();
    expect(page.textContent).not.toContain('small brackets for a balcony');
  });

  it('leaves the line out when the run is gone', () => {
    const { fixture, page, run } = open();

    run().flush(null, { status: 404, statusText: 'Not Found' });
    fixture.detectChanges();

    expect(page.textContent?.trim()).toBe('');
  });
});
