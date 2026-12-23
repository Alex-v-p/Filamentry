import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import { UnsavedChanges } from '../../shared/ui/surface';
import { createEditForm } from '../../shared/ui/forms/form/edit-form';
import { nameRule } from '../../shared/ui/forms/values/text-rules';
import { SessionState, SessionStore } from '../auth/session-store';
import { PendingSaves } from '../saves/pending-saves';
import { SURFACE_OPENER } from './shell-sources';
import { SignOut } from './sign-out';

afterEach(() => sessionStorage.clear());

describe('signing out anyway', () => {
  it('lets the changes of a form go, so that no draft of them is kept', async () => {
    const state = signal<SessionState>('signed_in');
    const session = {
      state,
      signOut: async () => {
        await Promise.resolve();
        state.set('signed_out');
      },
    };

    TestBed.configureTestingModule({
      providers: [
        { provide: SessionStore, useValue: session },
        { provide: PendingSaves, useValue: { hasAny: () => false, discardAll: vi.fn() } },
        { provide: SURFACE_OPENER, useValue: { open: () => ({ closed: Promise.resolve(true) }) } },
      ],
    });

    const form = TestBed.runInInjectionContext(() =>
      createEditForm<{ name: string }>({
        id: 'edit-model-1',
        record: { values: { name: 'Black E' }, version: 1 },
        fields: { name: { label: 'Name', noun: 'the name' } },
        rules: (path) => nameRule(path.name, 'Give the model a name.'),
        send: () => {
          throw new Error('Not saved in this test');
        },
      }),
    );

    form.fields.name().value.set('Black F');
    TestBed.tick();
    expect(TestBed.inject(UnsavedChanges).sentence()).not.toBeNull();

    await TestBed.inject(SignOut).run();
    TestBed.tick();

    expect(form.values()).toEqual({ name: 'Black E' });
    expect(Object.keys(sessionStorage)).toEqual([]);
  });
});
