import { TestBed } from '@angular/core/testing';
import { describe, expect, it } from 'vitest';

import { ResultQuestion } from './result-question';

describe('the result question', () => {
  // jsdom has no layout, so this holds the rules that keep "Cancelled" in sight.
  it('asks for the width of its choices and wraps them in a narrow window', async () => {
    const fixture = TestBed.createComponent(ResultQuestion);

    fixture.componentRef.setInput('result', null);
    fixture.componentRef.setInput('hasSeveral', true);
    await fixture.whenStable();

    const choices = (fixture.nativeElement as HTMLElement).querySelector('.seg')!;

    expect([...choices.classList]).toContain('flex-wrap');
    expect([...choices.classList]).toContain('flex-[999_1_auto]');
  });
});
