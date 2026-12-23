import { Component, computed, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import { injectSurface } from './open-surface';
import { SurfaceFrame, SurfaceMain } from './surface-frame';
import { createSurfaceStep } from './surface-step';
import { cleanUpPage, find, openPanes, press, setUpSurfaces, settle } from './surface-testing';
import { Surfaces } from './surfaces';

@Component({
  selector: 'app-test-step',
  imports: [SurfaceFrame, SurfaceMain],
  template: `
    <app-surface-frame>
      <div [hidden]="step.isOpen()">
        <button type="button" class="new" (click)="step.open()">New</button>
      </div>

      @if (step.isOpen()) {
        <input class="name" data-surface-step-focus (input)="name.set($any($event.target).value)" />
      }

      <button surfaceMain type="button" (click)="surface.close()">Done</button>
    </app-surface-frame>
  `,
})
class TestStep {
  readonly surface = injectSurface();

  readonly name = signal('');

  private readonly typed = computed(() => this.name().trim());

  readonly step = createSurfaceStep({
    title: 'New collection',
    sentence: () => (this.typed() ? 'The new collection isn’t saved.' : null),
    discard: () => this.name.set(''),
  });
}

async function openStep() {
  const { opener } = await setUpSurfaces();

  TestBed.inject(Surfaces).open(TestStep, { kind: 'dialog', title: 'Collections', origin: opener });
  await settle();
  find('.new').focus();
  find('.new').click();
  await settle();
}

async function typeName(): Promise<void> {
  const field = find('.name') as HTMLInputElement;

  field.value = 'Garden';
  field.dispatchEvent(new Event('input'));
  await settle();
}

afterEach(cleanUpPage);

describe('a step inside a dialog', () => {
  it('takes the focus, goes one step back on Escape and closes on the second', async () => {
    await openStep();

    expect(document.activeElement).toBe(find('.name'));

    press('Escape');
    await settle();

    expect(document.querySelector('.name')).toBeNull();
    expect(document.activeElement).toBe(find('.new'));

    press('Escape');
    await settle();

    expect(openPanes()).toHaveLength(0);
  });

  it('asks before going back with a typed name, and Discard stays in the dialog', async () => {
    await openStep();
    await typeName();

    press('Escape');
    await settle();

    expect(find('[data-surface-keep]')).toBeTruthy();

    (find('[data-surface-keep]').previousElementSibling as HTMLElement).click();
    await settle();

    expect(openPanes()).toHaveLength(1);
    expect(document.querySelector('.name')).toBeNull();
  });

  it('closes everything on a click outside, after asking', async () => {
    await openStep();
    await typeName();

    document.body.click();
    await settle();
    (find('[data-surface-keep]').previousElementSibling as HTMLElement).click();
    await settle();

    expect(openPanes()).toHaveLength(0);
  });
});
