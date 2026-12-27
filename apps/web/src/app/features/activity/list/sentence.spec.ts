import { inputBinding } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import type { SentencePart } from '../data/activity-types';
import { Sentence } from './sentence';

describe('a sentence of the history', () => {
  it('puts the parts after each other, with the code beside a spool name', async () => {
    const parts: SentencePart[] = [
      { type: 'text', text: 'Weighed ' },
      { type: 'link', kind: 'spool', id: 'white', name: 'White', code: 'W-02' },
    ];

    TestBed.configureTestingModule({ providers: [provideRouter([])] });
    const fixture = TestBed.createComponent(Sentence, {
      bindings: [inputBinding('parts', () => parts)],
    });

    await fixture.whenStable();
    const element = fixture.nativeElement as HTMLElement;

    expect(element.textContent).toBe('Weighed White W-02');
    expect(element.querySelector('a')!.getAttribute('href')).toBe('/filament/spools/white');
  });
});
