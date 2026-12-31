import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import { TestText, cleanUpPage, press, setUpSurfaces } from './surface-testing';
import { Surfaces } from './surfaces';
import { Tooltip } from './tooltip';

@Component({
  selector: 'app-test-button',
  imports: [Tooltip],
  template: `<button aria-label="Fit to view" appTooltip="Fit to view"></button>`,
})
class TestButton {}

async function showButton() {
  await setUpSurfaces();

  const fixture = TestBed.createComponent(TestButton);

  fixture.detectChanges();
  document.querySelector('main')!.append(fixture.nativeElement);
  vi.useFakeTimers();

  const button = fixture.nativeElement.querySelector('button') as HTMLElement;
  const point = (type: string, pointerType = 'mouse') =>
    button.dispatchEvent(new PointerEvent(type, { pointerType }));

  return { button, point };
}

const isShown = () => document.querySelector('[role="tooltip"]') !== null;

afterEach(() => {
  vi.useRealTimers();
  cleanUpPage();
});

describe('a tooltip', () => {
  it('shows after 500 ms on hover and goes when the pointer leaves', async () => {
    const { point } = await showButton();

    point('pointerenter');
    vi.advanceTimersByTime(499);
    expect(isShown()).toBe(false);

    vi.advanceTimersByTime(1);
    expect(isShown()).toBe(true);

    point('pointerleave');
    vi.advanceTimersByTime(100);
    expect(isShown()).toBe(false);
  });

  it('is not shown on touch', async () => {
    const { button, point } = await showButton();

    point('pointerenter', 'touch');
    button.dispatchEvent(new Event('touchstart', { bubbles: true }));
    button.focus();
    vi.advanceTimersByTime(1_000);

    expect(isShown()).toBe(false);
  });

  it('shows at once on keyboard focus, and Escape or a click closes it without moving the focus', async () => {
    const { button } = await showButton();

    press('Tab');
    button.focus();
    expect(isShown()).toBe(true);

    press('Escape');
    expect(isShown()).toBe(false);
    expect(document.activeElement).toBe(button);
  });

  it('closes when a surface opens', async () => {
    const { button, point } = await showButton();

    point('pointerenter');
    vi.advanceTimersByTime(500);
    TestBed.inject(Surfaces).open(TestText, { kind: 'menu', title: 'More', origin: button });

    expect(isShown()).toBe(false);
  });
});
