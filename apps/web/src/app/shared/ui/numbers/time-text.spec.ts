import { TestBed } from '@angular/core/testing';

import { TimeText } from './time-text';

describe('TimeText', () => {
  afterEach(() => vi.useRealTimers());

  it('keeps ticking', () => {
    vi.useFakeTimers({ now: Date.parse('2026-01-15T17:16:00Z') });

    const fixture = TestBed.createComponent(TimeText);

    fixture.componentRef.setInput('value', '2026-01-15T17:15:00Z');
    fixture.detectChanges();

    const time = fixture.nativeElement.querySelector('time') as HTMLElement;

    expect(time.textContent).toBe('1 min ago');

    vi.advanceTimersByTime(60_000);
    fixture.detectChanges();

    expect(time.textContent).toBe('2 min ago');
  });
});
