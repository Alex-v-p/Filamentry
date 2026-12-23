import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { of } from 'rxjs';

import { SurfaceFrame, Surfaces, UnsavedChanges } from '../../surface';
import { cleanUpPage, find, openPanes, setUpSurfaces, settle } from '../../surface/surface-testing';
import { createEditForm } from './edit-form';

const NAME = { name: 'Black E' };

/** The frame gets no `[unsaved]`: the form knows what changed. */
@Component({
  selector: 'app-test-edit',
  imports: [SurfaceFrame],
  template: `
    <app-surface-frame>
      <p>{{ form.values().name }}</p>
    </app-surface-frame>
  `,
})
class EditDrawer {
  readonly form = createEditForm({
    id: 'edit-spool-1',
    subject: 'Black E',
    record: { values: NAME, version: 1 },
    fields: { name: { label: 'Name', noun: 'the name' } },
    send: () => of(NAME),
    readCurrent: () => of({ values: NAME, version: 1, changedAt: null }),
  });

  constructor() {
    opened = this;
  }
}

let opened: EditDrawer;

async function onChangedDrawer() {
  await setUpSurfaces();

  const ref = TestBed.inject(Surfaces).open(EditDrawer, { kind: 'drawer', title: 'Edit' });

  await settle();
  opened.form.fields.name().value.set('Black');
  await settle();

  return { ref, unsaved: TestBed.inject(UnsavedChanges) };
}

describe('an edit form in a drawer', () => {
  beforeEach(() => sessionStorage.clear());

  afterEach(cleanUpPage);

  it('says once what changed', async () => {
    const { unsaved } = await onChangedDrawer();

    expect(unsaved.sentence()).toBe('You changed the name of Black E.');
  });

  it('stays with its values after Keep editing', async () => {
    const { ref, unsaved } = await onChangedDrawer();
    const mayLeave = unsaved.confirmLeaving();

    await settle();
    expect(openPanes()).toHaveLength(1);
    find('[data-surface-keep]').click();

    expect(await mayLeave).toBe(false);
    expect(ref.isOpen()).toBe(true);
    expect(opened.form.values().name).toBe('Black');
  });

  it('asks before the drawer closes too', async () => {
    const { ref } = await onChangedDrawer();

    find('[aria-label="Close"]').click();
    await settle();

    expect(ref.isOpen()).toBe(true);
    expect(find('[data-surface-keep]')).toBeTruthy();
  });
});
