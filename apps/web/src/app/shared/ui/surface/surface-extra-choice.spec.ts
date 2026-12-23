import { Component, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import { injectSurface } from './open-surface';
import { SurfaceFrame, SurfaceMain } from './surface-frame';
import { createSurfaceStep } from './surface-step';
import { cleanUpPage, find, openPanes, press, setUpSurfaces, settle } from './surface-testing';
import { Surfaces } from './surfaces';
import type { SurfaceKind } from './surface-types';

/** The save behind "Save figures", which answers when the test says so. */
let answerSave: (mayLeave: boolean) => void;

const run = vi.fn(() => new Promise<boolean>((resolve) => (answerSave = resolve)));

@Component({
  selector: 'app-test-figures',
  imports: [SurfaceFrame, SurfaceMain],
  template: `
    <app-surface-frame
      [unsaved]="typed() ? 'The figures aren’t saved.' : null"
      [extraChoice]="{ label: 'Save figures', run }"
    >
      <input class="grams" (input)="typed.set($any($event.target).value)" />

      <button type="button" class="new" (click)="step.open()">New</button>

      @if (step.isOpen()) {
        <input class="name" data-surface-step-focus (input)="name.set($any($event.target).value)" />
      }

      <button surfaceMain type="button" (click)="surface.close()">Done</button>
    </app-surface-frame>
  `,
})
class TestFigures {
  readonly surface = injectSurface();

  readonly run = run;

  readonly typed = signal('');

  readonly name = signal('');

  readonly step = createSurfaceStep({
    title: 'New collection',
    sentence: () => (this.name() ? 'The new collection isn’t saved.' : null),
    discard: () => this.name.set(''),
  });
}

async function type(selector: string, value: string): Promise<void> {
  const field = find(selector) as HTMLInputElement;

  field.value = value;
  field.dispatchEvent(new Event('input', { bubbles: true }));
  await settle();
}

const buttons = () => [...document.querySelectorAll<HTMLElement>('[data-surface-buttons] button')];

const button = (text: string) =>
  buttons().find((candidate) => candidate.textContent?.includes(text))!;

async function openFigures(kind: SurfaceKind) {
  await setUpSurfaces();
  run.mockClear();

  TestBed.inject(Surfaces).open(TestFigures, { kind, title: 'Figures' });
  await settle();
}

async function askAndSave(kind: SurfaceKind) {
  await openFigures(kind);
  await type('.grams', '12');
  press('Escape');
  await settle();
  button('Save figures').click();
  await settle();
}

afterEach(() => {
  vi.useRealTimers();
  cleanUpPage();
});

describe.each<SurfaceKind>(['drawer', 'dialog'])('a third button in a %s', (kind) => {
  it('runs once and holds the question until the answer', async () => {
    await askAndSave(kind);

    button('Saving').click();
    button('Discard').click();
    button('Keep editing').click();
    press('Escape');
    await type('.grams', '123');

    expect(run).toHaveBeenCalledOnce();
    expect(openPanes()).toHaveLength(1);
    expect(find('[data-surface-keep]')).toBeTruthy();

    answerSave(true);
    await settle();
    expect(openPanes()).toHaveLength(0);
  });

  it('stays in the surface when the answer is no', async () => {
    await askAndSave(kind);

    answerSave(false);
    await settle();

    expect(openPanes()).toHaveLength(1);
    expect(document.querySelector('[data-surface-keep]')).toBeNull();
  });
});

describe('the focus after a third button that says no', () => {
  it.each<SurfaceKind>(['drawer', 'dialog'])(
    'goes back to the field of a %s once that can take it',
    async (kind) => {
      await openFigures(kind);

      const field = find('.grams');
      const takesFocus: boolean[] = [];

      field.focus();
      await type('.grams', '12');
      press('Escape');
      await settle();
      button('Save figures').click();
      await settle();

      // The test browser lets the focus into an inert part; a real one doesn't.
      field.addEventListener('focus', () => takesFocus.push(!field.closest('[inert]')));
      answerSave(false);
      await settle();

      expect(document.activeElement).toBe(field);
      expect(takesFocus).toEqual([true]);
    },
  );
});

describe('a third button without an answer', () => {
  it('lets go after 15 s, and a late yes then closes nothing', async () => {
    await openFigures('drawer');
    await type('.grams', '12');
    press('Escape');
    await settle();

    vi.useFakeTimers();
    button('Save figures').click();
    await vi.advanceTimersByTimeAsync(15_000);
    vi.useRealTimers();
    await type('.grams', '123');
    answerSave(true);
    await settle();

    expect(openPanes()).toHaveLength(1);
  });
});

describe('a third button and a step', () => {
  it('is left out of the question about the step', async () => {
    await openFigures('dialog');
    find('.new').click();
    await settle();
    await type('.name', 'Garden');
    press('Escape');
    await settle();

    expect(find('[data-surface-keep]')).toBeTruthy();
    expect(button('Save figures')).toBeUndefined();
  });
});
