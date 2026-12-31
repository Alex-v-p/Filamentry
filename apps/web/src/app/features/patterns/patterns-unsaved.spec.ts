/** The pattern pages are the example others copy, so they ask and don't ask as a real page does. */
import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { UnsavedChanges } from '../../shared/ui/surface/leave-page';
import { cleanUpPage, find, setUpSurfaces, settle } from '../../shared/ui/surface/surface-testing';
import { Surfaces } from '../../shared/ui/surface/surfaces';
import { FORM_SURFACES } from '../../shared/ui/forms/pickers/form-surfaces';
import { FormsPatternsLive } from './forms-patterns-live';
import { SurfacesPatterns } from './surfaces-patterns';
import { CollectionData, CollectionDemo, CollectionStepDemo } from './surfaces-patterns-forms';

const PROVIDERS = [{ provide: FORM_SURFACES, useExisting: Surfaces }];

async function setUp(): Promise<void> {
  TestBed.configureTestingModule({
    providers: [provideHttpClient(), provideHttpClientTesting()],
  });
  await setUpSurfaces({ providers: PROVIDERS });
}

/** The words of the question, when one stands on the screen. */
const isAsking = () => document.body.textContent!.includes('Leave without saving?');

function type(input: HTMLElement, text: string): void {
  (input as HTMLInputElement).value = text;
  input.dispatchEvent(new Event('input', { bubbles: true }));
}

const button = (text: string) =>
  [...document.querySelectorAll('button')].find((found) => found.textContent?.trim() === text)!;

afterEach(cleanUpPage);

describe('the pattern pages', () => {
  it('holds nothing unsaved while the surfaces page is untouched', async () => {
    await setUp();

    const fixture = TestBed.createComponent(SurfacesPatterns);

    fixture.autoDetectChanges();
    await settle();
    // The standing examples press their buttons after they are drawn.
    await new Promise((resolve) => setTimeout(resolve, 150));

    expect(TestBed.inject(UnsavedChanges).sentence()).toBeNull();
  });

  it('asks before a typed collection name is lost, and not without one', async () => {
    await setUp();

    const open = async () => {
      const dialog = TestBed.inject(Surfaces).open<CollectionDemo, CollectionData>(CollectionDemo, {
        kind: 'dialog',
        title: 'New collection',
        data: { name: '' },
      });

      await settle();

      return dialog;
    };

    const empty = await open();

    button('Cancel').click();
    await settle();
    expect(empty.isOpen()).toBe(false);

    const typed = await open();

    type(find('.cdk-overlay-pane input'), 'Garden 2');
    await settle();
    button('Cancel').click();
    await settle();

    expect(typed.isOpen()).toBe(true);
    expect(isAsking()).toBe(true);
  });

  it('counts a tick as a change in the dialog with a step', async () => {
    await setUp();

    TestBed.inject(Surfaces).open(CollectionStepDemo, { kind: 'dialog', title: 'Add' });
    await settle();
    find('.cdk-overlay-pane input[type=checkbox]').click();
    await settle();
    button('Cancel').click();
    await settle();

    expect(isAsking()).toBe(true);
  });

  it('closes the dialog with a step on Cancel while nothing is ticked', async () => {
    await setUp();

    const dialog = TestBed.inject(Surfaces).open(CollectionStepDemo, {
      kind: 'dialog',
      title: 'Add',
    });

    await settle();
    button('Cancel').click();
    await settle();

    expect(dialog.isOpen()).toBe(false);
  });

  it('returns to "New collection" after its step, also when the click gave it no focus', async () => {
    await setUp();

    TestBed.inject(Surfaces).open(CollectionStepDemo, { kind: 'dialog', title: 'Add' });
    await settle();
    find('.cdk-overlay-pane input[type=checkbox]').focus();
    button('New collection').click();
    await settle();
    find('.cdk-overlay-pane [data-surface-step-focus]').dispatchEvent(
      new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }),
    );
    await settle();

    expect(document.activeElement).toBe(button('New collection'));
  });

  it('asks on Cancel in the whole form once something is typed', async () => {
    await setUp();

    const fixture = TestBed.createComponent(FormsPatternsLive);

    document.body.querySelector('main')!.append(fixture.nativeElement);
    fixture.autoDetectChanges();
    await settle();

    type(find('form input'), 'Black G');
    await settle();
    button('Cancel').click();
    await settle();

    expect((find('form input') as HTMLInputElement).value).toBe('Black G');
    expect(isAsking()).toBe(true);
  });
});
