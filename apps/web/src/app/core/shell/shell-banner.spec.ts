import { TestBed } from '@angular/core/testing';

import { ShellBanner } from './shell-banner';

describe('ShellBanner offline', () => {
  const LOADED_AT = Date.parse('2026-01-15T18:16:00+01:00');

  function render() {
    const fixture = TestBed.createComponent(ShellBanner);
    const element = fixture.nativeElement as HTMLElement;

    fixture.componentRef.setInput('connection', 'offline');
    fixture.componentRef.setInput('loadedAt', LOADED_AT);

    const at = async (seconds: number) => {
      fixture.componentRef.setInput('nowMs', LOADED_AT + seconds * 1000);
      await fixture.whenStable();

      return {
        all: element.textContent,
        announced: element.querySelector('[role="status"]')!.textContent,
      };
    };

    return at;
  }

  it('moves the age every 30 s and announces nothing that changes with it', async () => {
    const at = render();
    const first = await at(41);

    expect((await at(59)).all).toBe(first.all);

    const later = await at(60);

    expect(later.all).not.toBe(first.all);
    expect(later.announced).toBe(first.announced);
  });
});
