import { TestBed } from '@angular/core/testing';
import { afterEach, describe, expect, it } from 'vitest';

import { forgetKeptSaves } from '../../../core/saves/save-testing';
import {
  PAGE_URL,
  field,
  openStore,
  pageOf,
  press,
  refuse,
  revisionOf,
  settle,
  type,
} from '../testing/model-testing';
import { openRename } from './rename-dialog';
import { RevisionActions } from './revision-actions';

const SAVE_URL = '/api/v1/library/revisions/b';

afterEach(() => {
  forgetKeptSaves();
  document.body.replaceChildren();
});

describe('the name and note of a revision', () => {
  async function openNames() {
    const opened = await openStore(pageOf());

    openRename(opened.surfaces, { store: opened.store, revisionId: 'b' }, document.body);
    await settle();

    return opened;
  }

  it('keeps what is typed when the page is read again', async () => {
    const { element, readAgain } = await openNames();

    await type(element(), 'What changed', 'Shorter collar');
    await readAgain(pageOf({}, [revisionOf('b', { version: 2, note: 'Phone' })]));

    expect(field(element(), 'What changed').value).toBe('Shorter collar');
  });

  it('explains a blank revision name at Save and focuses the field', async () => {
    const { element, http } = await openNames();

    await type(element(), 'Name', '');
    await press(element(), 'Save');

    expect(element().querySelector('app-submit-summary')?.textContent).toContain(
      'Give the revision a name.',
    );
    expect(document.activeElement).toBe(field(element(), 'Name'));
    http.expectNone(SAVE_URL);
  });

  it('asks when the note was changed on another device', async () => {
    const { element, answer, http, request } = await openNames();

    await type(element(), 'What changed', 'Shorter collar');
    await press(element(), 'Save');
    refuse(request(SAVE_URL, 'PATCH'), 'changed_elsewhere');
    await settle();
    await answer(PAGE_URL, pageOf({}, [revisionOf('b', { version: 2, note: 'Phone' })]));

    expect(element().textContent).toContain('Phone');
    http.expectNone({ url: SAVE_URL, method: 'PATCH' });
  });
});

describe('using a revision that did not fit', () => {
  async function useA() {
    const opened = await openStore(
      pageOf({}, [revisionOf('b'), revisionOf('a', { status: 'poor_fit' })]),
      undefined,
      [RevisionActions],
    );
    const poor = opened.store.data()!.revisions[1];

    void TestBed.inject(RevisionActions).use(poor, document.body);
    await settle();

    return opened;
  }

  const PREFERRED_URL = '/api/v1/library/revisions/a/preferred';

  it('sends nothing when the owner keeps the one in use', async () => {
    const { element, http, store } = await useA();

    await press(element(), 'Keep revision b');

    http.expectNone(PREFERRED_URL);
    expect(store.data()!.in_use).toBe('b');
  });

  it('switches after the question', async () => {
    const { element, request, store } = await useA();

    await press(element(), 'Use revision a');

    request(PREFERRED_URL, 'PUT');
    expect(store.data()!.in_use).toBe('a');
  });
});
