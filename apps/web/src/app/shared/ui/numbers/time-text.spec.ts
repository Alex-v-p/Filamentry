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

  it('shows the full time for a mouse or keyboard, not for a finger, and outside the page', () => {
    const fixture = TestBed.createComponent(TimeText);

    fixture.componentRef.setInput('value', new Date(Date.now() - 300_000).toISOString());
    fixture.detectChanges();

    const element = fixture.nativeElement as HTMLElement;
    const target = element.querySelector<HTMLElement>('[tabindex]')!;
    const tip = () => document.querySelector('.tip');
    const fire = (type: string, pointerType = '') => {
      const event = new Event(type);

      Object.assign(event, { pointerType });
      target.dispatchEvent(event);
    };

    vi.useFakeTimers();
    document.body.append(element);

    fire('pointerenter', 'touch');
    vi.advanceTimersByTime(1_000);
    expect(tip()).toBeNull();

    document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', bubbles: true }));
    target.focus();
    expect(tip()?.textContent).toContain(target.querySelector('[hidden]')!.textContent);
    expect(element.contains(tip())).toBe(false);

    // Whoever has the focus keeps reading.
    fire('pointerleave', 'mouse');
    vi.advanceTimersByTime(1_000);
    expect(tip()).not.toBeNull();

    target.blur();
    expect(tip()).toBeNull();
    element.remove();
  });
});
