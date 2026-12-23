import { TestBed } from '@angular/core/testing';

import { Working } from './working';

describe('Working', () => {
  afterEach(() => vi.useRealTimers());

  it('never says that work ran longer than it did', () => {
    vi.useFakeTimers({ now: 100_000 });

    const fixture = TestBed.createComponent(Working);

    fixture.componentRef.setInput('step', 'Reading');
    fixture.componentRef.setInput('startedAtMs', 100_000 - 61_000);
    fixture.detectChanges();

    expect(fixture.nativeElement.textContent).toContain('1 min.');
  });
});
