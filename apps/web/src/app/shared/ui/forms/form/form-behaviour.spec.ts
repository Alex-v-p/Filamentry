import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { FormField } from '@angular/forms/signals';
import { of, throwError } from 'rxjs';

import { ApiProblem } from '../../../../core/api/problem';
import { fakeSaving, forgetKeptSaves } from '../../../../core/saves/save-testing';
import { cleanUpPage, press, settle, setUpSurfaces } from '../../surface/surface-testing';
import { Surfaces } from '../../surface/surfaces';
import { FakeSurfaces } from '../fake-surfaces';
import { TextAreaField } from '../fields/text-area-field';
import { TextField } from '../fields/text-field';
import { FORM_SURFACES } from '../pickers/form-surfaces';
import { nameRule } from '../values/text-rules';
import { askConflictsInDialog } from './conflict-dialog';
import { createEditForm } from './edit-form';
import { EditFormDirective } from './edit-form-directive';
import { MistakeSummary } from './form-messages';
import { FieldDescriptions } from './merge';

const KEYS = ['name', 'brand', 'shop', 'lot', 'place', 'label', 'notes'] as const;

type Values = Record<(typeof KEYS)[number], string>;

@Component({
  imports: [EditFormDirective, FormField, MistakeSummary, TextAreaField, TextField],
  template: `
    <form [appEditForm]="form">
      <app-mistake-summary />

      @for (key of keys; track key) {
        @if (key === 'notes') {
          <app-text-area-field [label]="key" [formField]="$any(form.fields)[key]" />
        } @else {
          <app-text-field [label]="key" [formField]="$any(form.fields)[key]" />
        }
      }

      <button type="submit">Save</button>
    </form>
  `,
})
class Host {
  static keys: readonly (keyof Values)[] = KEYS;

  static send = () => of(null as unknown);

  static current = { name: 'Theirs' } as Values;

  readonly keys = Host.keys;

  readonly form = createEditForm<Values>({
    id: 'spool',
    record: {
      values: Object.fromEntries(this.keys.map((key) => [key, ''])) as Values,
      version: 1,
    },
    fields: Object.fromEntries(
      this.keys.map((key) => [key, { label: key, noun: `the ${key}` }]),
    ) as unknown as FieldDescriptions<Values>,
    rules: (path) => {
      nameRule(path.name, 'Give it a name.');

      if (this.keys.includes('lot')) {
        nameRule(path.lot, 'Enter the lot.');
      }
    },
    send: () => Host.send(),
    readStored: () => of(null),
    whenClosed: {
      name: ({ name }) => name,
      about: 'Spool',
      reopen: () => undefined,
      saved: () => undefined,
    },
    readCurrent: () => of({ values: Host.current, version: 2, changedAt: null }),
  });

  constructor() {
    askConflictsInDialog(this.form, { title: 'This changed on another device', what: 'It' });
  }
}

async function setup(keys: readonly (keyof Values)[]) {
  Host.keys = keys;
  Host.send = vi.fn(() => of(null as unknown));

  const fixture = TestBed.createComponent(Host);
  const page = fixture.nativeElement as HTMLElement;

  document.body.append(page);
  await fixture.whenStable();

  return {
    fixture,
    page,
    form: fixture.componentInstance.form,
    press: async (element: Element, key: string, modifiers: KeyboardEventInit = {}) => {
      element.dispatchEvent(
        new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true, ...modifiers }),
      );
      await fixture.whenStable();
    },
  };
}

describe('EditFormDirective', () => {
  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [...fakeSaving().providers, { provide: FORM_SURFACES, useExisting: FakeSurfaces }],
    });
  });

  afterEach(forgetKeptSaves);

  it('saves with Enter in a one-line field, and with Ctrl or Cmd and Enter in a text area', async () => {
    const { page, form, press } = await setup(['name', 'notes']);
    const area = page.querySelector('textarea')!;

    form.fields.name().value.set('Black E');
    await press(area, 'Enter');
    expect(Host.send).not.toHaveBeenCalled();

    await press(area, 'Enter', { ctrlKey: true });
    form.fields.name().value.set('Black F');
    await press(area, 'Enter', { metaKey: true });
    form.fields.name().value.set('Black G');
    await press(page.querySelector('input')!, 'Enter');
    expect(Host.send).toHaveBeenCalledTimes(3);

    // F2: the next Enter finishes an unchanged edit without another write.
    await press(page.querySelector('input')!, 'Enter');
    expect(Host.send).toHaveBeenCalledTimes(3);
  });

  it('puts the focus in the first wrong field of a short form and shows every mistake', async () => {
    const { page, press } = await setup(['brand', 'name', 'lot']);
    const [brand, name] = page.querySelectorAll('input');

    brand.focus();
    await press(brand, 'Enter');

    expect(document.activeElement).toBe(name);
    expect(page.querySelectorAll('app-error-text')).toHaveLength(2);
  });

  it('focuses the first mistake even in a long form and keeps the list tappable (F2)', async () => {
    const { page, press } = await setup(KEYS);
    const inputs = page.querySelectorAll('input');

    await press(inputs[0], 'Enter');

    const summary = page.querySelector<HTMLElement>('app-mistake-summary [role=alert]')!;

    expect(document.activeElement).toBe(inputs[KEYS.indexOf('name')]);

    summary.querySelectorAll('button')[1].click();
    expect(document.activeElement).toBe(inputs[KEYS.indexOf('lot')]);
  });

  it('asks about a conflict in a dialog and goes back to the form on Cancel', async () => {
    const { fixture, form, page } = await setup(['name']);
    const input = page.querySelector('input')!;
    const surfaces = TestBed.inject(FakeSurfaces);

    Host.send = () =>
      throwError(
        () =>
          new ApiProblem({ kind: 'problem', status: 409, code: 'changed_elsewhere', detail: '' }),
      );
    input.focus();
    form.fields.name().value.set('Mine');

    expect(await form.save()).toBe('asking');
    await fixture.whenStable();
    expect(surfaces.current?.options.kind).toBe('dialog');

    surfaces.current!.element.querySelector('button')!.click();
    await fixture.whenStable();

    expect(surfaces.current).toBeNull();
    expect(form.question()).toBeNull();
    expect(document.activeElement).toBe(input);
    expect(form.fields.name().value()).toBe('Mine');
  });

  // With the real surfaces: they give the focus back to Save before the form hears of the closing.
  it('goes to the last field when the question from Save is closed with Escape', async () => {
    await setUpSurfaces({ providers: [{ provide: FORM_SURFACES, useExisting: Surfaces }] });

    const { form, page } = await setup(['name']);
    const input = page.querySelector('input')!;
    const save = page.querySelector<HTMLButtonElement>('button[type=submit]')!;

    Host.send = () =>
      throwError(
        () =>
          new ApiProblem({ kind: 'problem', status: 409, code: 'changed_elsewhere', detail: '' }),
      );
    input.focus();
    form.fields.name().value.set('Mine');
    save.focus();

    await form.save();
    await settle();

    press('Escape');
    await settle();

    expect(form.question()).toBeNull();
    expect(document.activeElement).toBe(input);

    page.remove();
    cleanUpPage();
  });

  it('goes to the mistake when "Use mine" finds one', async () => {
    const { fixture, form, page } = await setup(['brand', 'name']);
    const [brand, name] = page.querySelectorAll('input');
    const surfaces = TestBed.inject(FakeSurfaces);

    brand.focus();
    form.refresh({ values: { ...form.values(), name: 'Theirs' }, version: 2, changedAt: null });
    form.fields.name().value.set(' ');
    form.refresh({ values: { ...form.values(), name: 'Third' }, version: 3, changedAt: null });
    form.showChangedElsewhere();
    await fixture.whenStable();

    [...surfaces.current!.element.querySelectorAll('button')].at(-1)!.click();
    await fixture.whenStable();

    expect(surfaces.current).toBeNull();
    expect(Host.send).not.toHaveBeenCalled();
    expect(document.activeElement).toBe(name);
  });
});
