import { TestBed } from '@angular/core/testing';

import { ShowMore } from './show-more';

function setup() {
  vi.useFakeTimers();

  const fixture = TestBed.createComponent(ShowMore);
  const element = fixture.nativeElement as HTMLElement;
  const asked = vi.fn();
  const set = (name: string, value: unknown) => {
    fixture.componentRef.setInput(name, value);
    fixture.detectChanges();
  };

  fixture.componentInstance.more.subscribe(asked);
  fixture.componentRef.setInput('noun', 'models');
  fixture.componentRef.setInput('shown', 24);
  set('total', 61);

  return { fixture, set, asked, button: () => element.querySelector('button')! };
}

describe('ShowMore', () => {
  afterEach(() => vi.useRealTimers());

  it('blocks a second click at once but shows busy only after 300 ms', () => {
    const { fixture, set, asked, button } = setup();

    set('busy', true);
    button().click();
    expect(asked).not.toHaveBeenCalled();

    vi.advanceTimersByTime(299);
    fixture.detectChanges();
    expect(button().getAttribute('aria-busy')).toBeNull();

    vi.advanceTimersByTime(1);
    fixture.detectChanges();
    expect(button().getAttribute('aria-busy')).toBe('true');
  });

  it('keeps the same button, and so the focus, when loading failed', () => {
    const { set, button } = setup();
    const before = button();

    set('failed', true);

    expect(button()).toBe(before);
  });
});
