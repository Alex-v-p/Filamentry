import { TestBed } from '@angular/core/testing';

import { cleanUpPage } from '../../../shared/ui/surface/surface-testing';
import { answer, button, setUpOrganise, toastText } from '../select/organise-testing';
import { LibraryChanges } from './library-changes';

describe('Undo', () => {
  afterEach(cleanUpPage);

  it('offers no second try when the server says it can never work', async () => {
    const http = await setUpOrganise();

    TestBed.inject(LibraryChanges).undo('event-1');
    await answer(
      http,
      '/api/v1/library/undo/event-1',
      { code: 'cannot_be_undone', detail: 'It changed since.', status: 409, about_key: true },
      409,
    );

    expect(toastText()).toContain('It changed since.');
    expect(() => button('Try again')).toThrow();
  });
});
