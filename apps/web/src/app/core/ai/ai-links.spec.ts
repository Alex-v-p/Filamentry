import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';

import { aiLinks, answerLink } from './ai-links';

describe('AI addresses', () => {
  it('passes query filters in the server’s order and keeps the run ID separate from words', () => {
    TestBed.configureTestingModule({ providers: [provideRouter([])] });
    const router = TestBed.inject(Router);
    const results = aiLinks.results(router, 'run', {
      filters: [
        { name: 'maxg', values: ['50'] },
        { name: 'colour', values: ['Black'] },
        { name: 'material', values: ['PETG'] },
        { name: 'q', values: ['brackets'] },
        { name: 'answer', values: ['another-run'] },
      ],
      taken_for: [],
      unused_words: [],
    });

    expect(router.serializeUrl(results)).toBe(
      '/?maxg=50&colour=Black&material=PETG&q=brackets&sort=least_filament&question=run',
    );
  });

  it('leaves out destinations with no approved app link', () => {
    expect(answerLink('external', 'https://example.invalid')).toBeNull();
    expect(answerLink('revision', 'revision')).toBeNull();
    expect(answerLink('print', 'one')).toBe('/printer/prints/one');
  });
});
