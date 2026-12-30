import { HttpTestingController } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { PendingSaves } from '../../../core/saves/pending-saves';

import {
  cleanUpPage,
  find,
  press as pressKey,
  settle,
} from '../../../shared/ui/surface/surface-testing';
import { UnsavedToast } from '../../../shared/ui/toast/unsaved-toast';
import { model } from '../data/library-testing';
import {
  answer,
  dialogText,
  loseAnswer,
  press,
  setUpOrganise,
  toastText,
  type,
} from '../select/organise-testing';
import { CollectionDialogs } from './collection-dialogs';

const COLLECTIONS = '/api/v1/library/collections';

const collection = (id: string, name: string) => ({
  id,
  name,
  version: 1,
  models: 0,
  last_used_at: '2026-01-01T00:00:00Z',
});

const ticked = () =>
  [...document.querySelectorAll<HTMLInputElement>('input[type=checkbox]')].map(
    (box) => box.checked,
  );

describe('"New collection" inside the picker', () => {
  let http: HttpTestingController;

  beforeEach(async () => {
    sessionStorage.clear();
    http = await setUpOrganise();

    const models = ['comb', 'hook'].map((id) => model({ id, name: id }));

    TestBed.inject(CollectionDialogs).addToCollection(['comb', 'hook'], find('#opener'), models);
    await answer(http, COLLECTIONS, [collection('storage', 'Storage')]);
    find('input[type=checkbox]').click();
    await settle();
    await press('New collection');
  });

  afterEach(cleanUpPage);

  it('keeps checked collections when Enter is pressed in search', async () => {
    await press('Cancel');
    await type('app-collection-picker input[type="search"]', 'Stor');
    const search = find('app-collection-picker input[type="search"]') as HTMLInputElement;
    expect(search.form).toBeNull();
    const enter = new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true });
    search.dispatchEvent(enter);
    await settle();

    expect(enter.defaultPrevented).toBe(true);
    expect(ticked()).toEqual([true]);
    http.expectNone('/api/v1/library/bulk/collections');
  });

  it('comes back with the new one ticked and adds nothing yet', async () => {
    await type('app-new-collection-fields input', 'Garden');
    await press('Create');
    await answer(http, COLLECTIONS, { id: 'garden', event_id: 'event-1' });
    await answer(http, COLLECTIONS, [
      collection('garden', 'Garden'),
      collection('storage', 'Storage'),
    ]);

    expect(ticked()).toEqual([true, true]);
    http.expectNone('/api/v1/library/bulk/collections');
  });

  it('keeps the ticks on Escape, and asks first once a name is typed', async () => {
    await type('app-new-collection-fields input', 'Garden');
    pressKey('Escape');
    await settle();

    expect(dialogText()).toContain('The new collection “Garden” isn’t made yet.');

    await press('Discard changes');

    expect(ticked()).toEqual([true]);
  });

  /** Create gets no answer and the step is left, which asks nothing. */
  async function leaveWithoutAnswer(): Promise<void> {
    await type('app-new-collection-fields input', 'Garden');
    await press('Create');
    await loseAnswer(http, COLLECTIONS);
    pressKey('Escape');
    await settle();

    expect(dialogText()).not.toContain('isn’t made yet');
    expect(ticked()).toEqual([true]);
  }

  async function lookUp(outcome: object): Promise<void> {
    void TestBed.inject(PendingSaves).lookUpNow();
    await settle();
    http.expectOne((request) => request.url.endsWith('/outcome')).flush(outcome);
    await settle();
  }

  it('brings the typed name back when it turns out not to be saved', async () => {
    // As the app does at the start: it offers to open a form again.
    TestBed.inject(UnsavedToast);
    await leaveWithoutAnswer();
    await press('Cancel');
    await press('Discard changes');
    await lookUp({ state: 'closed' });
    await press('Open again');

    const field = document.querySelector<HTMLInputElement>('app-text-field input');

    expect(field?.value).toBe('Garden');
  });

  it('says that it was made when that turns out after the step closed', async () => {
    await leaveWithoutAnswer();
    await lookUp({ state: 'done', result: { id: 'garden', event_id: 'event-1' } });

    expect(toastText()).toContain('Collection “Garden” created');
  });
});
