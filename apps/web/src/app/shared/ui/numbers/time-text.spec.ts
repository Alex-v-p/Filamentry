import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import { DemoState } from '../../../core/demo/demo-state';
import { PRINTER_STATUS_SOURCE } from '../../../core/shell/shell-sources';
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

  it('uses the recording clock for demo items and gives full dates under another source', () => {
    const now = Date.parse('2026-12-28T17:16:00Z');
    const recording = Date.parse('2026-01-15T17:16:00Z');
    const usesFullDates = signal(false);

    vi.useFakeTimers({ now });
    TestBed.configureTestingModule({
      providers: [
        { provide: DemoState, useValue: { usesFullDates } },
        {
          provide: PRINTER_STATUS_SOURCE,
          useValue: { snapshot: signal({ clockOffsetMs: recording - now }) },
        },
      ],
    });

    const fixture = TestBed.createComponent(TimeText);
    fixture.componentRef.setInput('value', '2026-01-15T18:45:00Z');
    fixture.componentRef.setInput('demo', true);
    fixture.detectChanges();

    const time = fixture.nativeElement.querySelector('time') as HTMLElement;

    expect(time.textContent).toBe('today, 19:45');

    usesFullDates.set(true);
    fixture.detectChanges();

    expect(time.textContent).toBe('Thu 15 Jan 2026, 19:45');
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
