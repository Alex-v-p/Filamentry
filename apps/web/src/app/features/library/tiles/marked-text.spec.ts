import { TestBed } from '@angular/core/testing';

import { MarkedText } from './marked-text';

describe('a line with marked words', () => {
  it('adds no spaces around them', async () => {
    const fixture = TestBed.createComponent(MarkedText);

    fixture.componentRef.setInput('text', 'Its name has sleeve.');
    fixture.componentRef.setInput('ranges', [{ start: 13, end: 19 }]);
    await fixture.whenStable();

    expect((fixture.nativeElement as HTMLElement).textContent).toBe('Its name has sleeve.');
  });
});
