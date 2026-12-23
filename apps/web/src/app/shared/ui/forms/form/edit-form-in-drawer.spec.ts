import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { NEVER, Observable, Subject, of } from 'rxjs';

import { SurfaceFrame, Surfaces, UnsavedChanges } from '../../surface';
import { cleanUpPage, find, openPanes, setUpSurfaces, settle } from '../../surface/surface-testing';
import { ConflictDialog } from './conflict-dialog';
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
    send: () => answer,
    hasOwnLimit: true,
    readStored: () => of(NAME),
    whenClosed: {
      name: ({ name }) => name,
      about: 'Spool',
      reopen: () => undefined,
      saved: () => undefined,
    },
    readCurrent: () => of({ values: NAME, version: 1, changedAt: null }),
  });

  constructor() {
    opened = this;
  }
}

let opened: EditDrawer;

/** What the server says to a save. */
let answer: Observable<typeof NAME> = NEVER;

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

describe('an upload in a drawer', () => {
  beforeEach(() => sessionStorage.clear());

  afterEach(() => {
    vi.useRealTimers();
    cleanUpPage();
  });

  it('keeps the drawer closed to X for as long as it takes', async () => {
    const upload = new Subject<typeof NAME>();

    answer = upload;

    const { ref } = await onChangedDrawer();

    vi.useFakeTimers();
    void opened.form.save();
    // As a drawer that also tells it by itself.
    ref.setSaving(true);
    await vi.advanceTimersByTimeAsync(60_000);
    vi.useRealTimers();

    find('[aria-label="Close"]').click();
    await settle();
    expect(ref.isOpen()).toBe(true);
    expect(document.querySelector('[data-surface-keep]')).toBeNull();

    upload.next(NAME);
    await settle();
    expect(ref.saving()).toBe(false);
  });
});

describe('the question about a newer version, in a dialog', () => {
  afterEach(cleanUpPage);

  it('starts on its title, so that a second Enter chooses nothing', async () => {
    await onChangedDrawer();

    const { form } = opened;

    form.refresh({ values: { name: 'Theirs' }, version: 2, changedAt: null });
    form.showChangedElsewhere();
    TestBed.inject(Surfaces).open(ConflictDialog, {
      kind: 'dialog',
      title: 'This spool changed on another device',
      data: { what: 'The spool', form },
      keepsBelow: true,
    });
    await settle();
    await settle();

    expect(document.activeElement?.textContent).toContain('This spool changed on another device');
  });
});
