import { TestBed } from '@angular/core/testing';

import { cleanUpPage } from '../../../shared/ui/surface/surface-testing';
import { answer, button, setUpOrganise, toastText } from '../select/organise-testing';
import { LibraryChanges } from './library-changes';

describe('Undo', () => {
  afterEach(cleanUpPage);

  it.each([
    ['cannot_be_undone', 'It changed since.'],
    ['planned', 'It’s in your plan. Take it out first.'],
  ])('offers no second try after the refusal %s', async (code, detail) => {
    sessionStorage.clear();

    const http = await setUpOrganise();

    TestBed.inject(LibraryChanges).undo('event-1');
    await answer(
      http,
      '/api/v1/library/undo/event-1',
      { code, detail, status: 409, about_key: true },
      409,
    );

    expect(toastText()).toContain(detail);
    expect(() => button('Try again')).toThrow();
  });
});
