import { Component, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import { Button } from './button';

@Component({
  imports: [Button],
  template: `
    <form (submit)="submitted($event)">
      <button
        appButton
        type="submit"
        reasonId="reason"
        [busy]="busy()"
        [saving]="saving()"
        [unavailable]="unavailable()"
        (click)="clicks = clicks + 1"
      >
        Save weight
      </button>
    </form>
  `,
})
class Host {
  readonly busy = signal(false);
  readonly saving = signal(false);
  readonly unavailable = signal(false);

  clicks = 0;
  submits = 0;

  submitted(event: Event): void {
    event.preventDefault();
    this.submits += 1;
  }
}

function setup() {
  const fixture = TestBed.createComponent(Host);
  const button = (fixture.nativeElement as HTMLElement).querySelector('button')!;

  document.body.append(fixture.nativeElement);
  fixture.detectChanges();

  return { fixture, host: fixture.componentInstance, button };
}

describe('Button', () => {
  beforeEach(() => vi.useFakeTimers());

  afterEach(() => vi.useRealTimers());

  it('blocks a second click at once and shows it is busy after 300 ms', () => {
    const { fixture, host, button } = setup();

    button.focus();
    host.busy.set(true);
    fixture.detectChanges();
    button.click();

    expect(host.clicks).toBe(0);
    expect(host.submits).toBe(0);
    expect(button.hasAttribute('aria-busy')).toBe(false);

    vi.advanceTimersByTime(300);
    fixture.detectChanges();

    expect(button.getAttribute('aria-busy')).toBe('true');
    expect(button.getAttribute('aria-disabled')).toBe('true');
    expect(document.activeElement).toBe(button);
    // The words that set the width stay in place.
    expect(button.textContent).toContain('Save weight');

    host.busy.set(false);
    fixture.detectChanges();
    button.click();
    expect(host.submits).toBe(1);
  });

  it('shows saving at once', () => {
    const { fixture, host, button } = setup();

    host.saving.set(true);
    fixture.detectChanges();

    expect(button.getAttribute('aria-busy')).toBe('true');
  });

  it('is focusable and tied to its reason when not available, and does nothing', () => {
    const { fixture, host, button } = setup();

    host.unavailable.set(true);
    fixture.detectChanges();
    button.focus();
    button.click();

    expect(document.activeElement).toBe(button);
    expect(button.getAttribute('aria-describedby')).toBe('reason');
    expect(host.clicks + host.submits).toBe(0);
  });
});
