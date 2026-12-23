import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { NEVER, Observable } from 'rxjs';

import { UnsavedChanges } from '../../shared/ui/surface';
import { createEditForm } from '../../shared/ui/forms/form/edit-form';
import { nameRule } from '../../shared/ui/forms/values/text-rules';
import { SessionState, SessionStore } from '../auth/session-store';
import { FakeLookUps } from '../saves/save-testing';
import { SaveOutcomes } from '../saves/save-outcomes';
import { SURFACE_OPENER } from './shell-sources';
import { SignOut } from './sign-out';

/** A form in which the name was changed, and an owner who chooses "Sign out anyway". */
function setup(send: () => Observable<unknown>) {
  const state = signal<SessionState>('signed_in');
  const session = {
    state,
    session: () => null,
    signOut: async () => {
      await Promise.resolve();
      state.set('signed_out');
    },
  };

  TestBed.configureTestingModule({
    providers: [
      { provide: SessionStore, useValue: session },
      { provide: SaveOutcomes, useValue: new FakeLookUps() },
      { provide: SURFACE_OPENER, useValue: { open: () => ({ closed: Promise.resolve(true) }) } },
    ],
  });

  const form = TestBed.runInInjectionContext(() =>
    createEditForm<{ name: string }>({
      id: 'edit-model-1',
      record: { values: { name: 'Black E' }, version: 1 },
      fields: { name: { label: 'Name', noun: 'the name' } },
      rules: (path) => nameRule(path.name, 'Give the model a name.'),
      send,
      readStored: () => NEVER,
      whenClosed: {
        name: ({ name }) => name,
        about: 'Model',
        reopen: () => undefined,
        saved: () => undefined,
      },
    }),
  );

  form.fields.name().value.set('Black F');
  TestBed.tick();

  const signOut = async () => {
    await TestBed.inject(SignOut).run();
    TestBed.tick();
  };

  return { form, signOut };
}

afterEach(() => sessionStorage.clear());

describe('signing out anyway', () => {
  it('lets the changes of a form go, so that no draft of them is kept', async () => {
    const { form, signOut } = setup(() => {
      throw new Error('Not saved in this test');
    });

    expect(TestBed.inject(UnsavedChanges).sentence()).not.toBeNull();

    await signOut();

    expect(form.values()).toEqual({ name: 'Black E' });
    expect(Object.keys(sessionStorage)).toEqual([]);
  });
});
