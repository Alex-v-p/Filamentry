import { TestBed } from '@angular/core/testing';

import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import { press, setUpOrganise, type } from '../select/organise-testing';
import { NamedThings } from './named-things';
import { LONGEST_TAG } from './tag-suggestions';

describe('renaming', () => {
  afterEach(cleanUpPage);

  it('sends no tag name that is longer than a tag may be', async () => {
    sessionStorage.clear();

    const http = await setUpOrganise();

    TestBed.inject(NamedThings).rename('tag', { id: 't1', name: 'desk', version: 1, models: 1 });
    await settle();
    await type('app-text-field input', 'x'.repeat(LONGEST_TAG + 1));
    await press('Rename');

    http.expectNone('/api/v1/library/tags/t1');
  });
});
