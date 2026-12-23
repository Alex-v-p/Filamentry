import { TestBed } from '@angular/core/testing';

import { StepperField } from './stepper-field';

function setup(value: number, inputs: Record<string, unknown> = {}) {
  const fixture = TestBed.createComponent(StepperField);

  fixture.componentRef.setInput('label', 'Copies');
  fixture.componentRef.setInput('value', value);
  Object.entries(inputs).forEach(([name, input]) => fixture.componentRef.setInput(name, input));
  fixture.detectChanges();

  const [less, more] = (fixture.nativeElement as HTMLElement).querySelectorAll('button');
  const point = (button: Element, type: string) =>
    button.dispatchEvent(new MouseEvent(type, { bubbles: true, button: 0, detail: 1 }));

  return { stepper: fixture.componentInstance, less, more, point };
}

describe('StepperField', () => {
  beforeEach(() => vi.useFakeTimers());

  afterEach(() => vi.useRealTimers());

  it('repeats every 150 ms after holding for 500 ms, and the release is not one more step', () => {
    const { stepper, more, point } = setup(0);

    point(more, 'pointerdown');
    vi.advanceTimersByTime(499);
    expect(stepper.value()).toBe(0);

    vi.advanceTimersByTime(1);
    expect(stepper.value()).toBe(1);

    vi.advanceTimersByTime(300);
    expect(stepper.value()).toBe(3);

    point(more, 'pointerup');
    point(more, 'click');
    vi.advanceTimersByTime(1000);
    expect(stepper.value()).toBe(3);

    more.click();
    expect(stepper.value()).toBe(4);
  });

  it('stays within its limits and lands on whole steps', () => {
    const { stepper, less, more } = setup(17, { step: 5, most: 20 });

    more.click();
    expect(stepper.value()).toBe(20);

    more.click();
    expect(stepper.value()).toBe(20);

    stepper.value.set(3);
    less.click();
    less.click();
    expect(stepper.value()).toBe(0);
  });
});

describe('a field without a form', () => {
  it('still says what is wrong with typed text after leaving it', () => {
    const fixture = TestBed.createComponent(StepperField);
    const page = fixture.nativeElement as HTMLElement;

    fixture.componentRef.setInput('label', 'Copies');
    fixture.detectChanges();

    const input = page.querySelector('input')!;

    input.value = 'two';
    input.dispatchEvent(new Event('input'));
    fixture.detectChanges();
    expect(page.querySelector('app-error-text')).toBeNull();

    input.dispatchEvent(new Event('blur'));
    fixture.detectChanges();
    expect(page.querySelector('app-error-text')).not.toBeNull();
  });
});
