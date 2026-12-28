import { HttpTestingController } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { PendingSaves } from '../../../core/saves/pending-saves';

import { Surfaces } from '../../../shared/ui/surface';
import { cleanUpPage, find, settle } from '../../../shared/ui/surface/surface-testing';
import { UnsavedToast } from '../../../shared/ui/toast/unsaved-toast';
import {
  CHANGED_ELSEWHERE,
  answer,
  dialogText,
  loseAnswer,
  press,
  setUpOrganise,
  toastText,
  type,
} from '../select/organise-testing';
import { ModelDetail, OtherNamesData, OtherNamesDialog } from './other-names-dialog';

const MODEL = '/api/v1/library/models/comb';

const detail = (changes: Partial<ModelDetail> = {}) =>
  ({
    id: 'comb',
    name: 'Cable comb',
    version: 1,
    aliases: ['kabelkam'],
    collections: [],
    description: null,
    creator: null,
    origin: null,
    licence: null,
    attribution: null,
    notes: null,
    ...changes,
  }) as ModelDetail;

describe('other names of a model', () => {
  let http: HttpTestingController;

  beforeEach(async () => {
    sessionStorage.clear();
    http = await setUpOrganise();
    TestBed.inject(Surfaces).open<OtherNamesDialog, OtherNamesData>(OtherNamesDialog, {
      kind: 'dialog',
      title: 'Other names',
      data: { model: detail(), reopen: () => undefined },
    });
    await settle();
    await type('app-text-field input', 'cable brush');
  });

  afterEach(cleanUpPage);

  /** Presses Save and says that another device saved first. */
  async function saveAfter(current: ModelDetail): Promise<void> {
    await press('Save names');
    await answer(http, MODEL, CHANGED_ELSEWHERE, 409);
    await answer(http, MODEL, current);
  }

  const sentBody = () => http.expectOne(MODEL).request.body;

  it('sends the whole list once', async () => {
    await press('Save names');

    expect(sentBody()).toMatchObject({ version: 1, aliases: ['kabelkam', 'cable brush'] });
  });

  it('splits a list at commas and can undo the whole save', async () => {
    await type('app-text-field input', 'wire comb, cable brush,  WIRE COMB , ');
    await press('Save names');

    const names = ['kabelkam', 'wire comb', 'cable brush'];
    const saved = http.expectOne(MODEL);

    expect(saved.request.body.aliases).toEqual(names);
    saved.flush(detail({ version: 2, aliases: names }));
    await settle();

    expect(toastText()).toContain('Other names saved');
    await press('Undo');

    const undone = http.expectOne(MODEL);

    expect(undone.request.body).toMatchObject({ version: 2, aliases: ['kabelkam'] });
    undone.flush(detail({ version: 3 }));
    await settle();
    expect(toastText()).toContain('Undone');
  });

  it('does not send or announce a save for a duplicate-only entry', async () => {
    await type('app-text-field input', 'Kábelkam, Kabelkam');
    await press('Save names');

    http.expectNone(MODEL);
    expect(toastText()).not.toContain('Other names saved');
  });

  it('keeps the first spelling of a name with the same alias key and offers Undo', async () => {
    await type('app-text-field input', 'Kábelkam, wire comb, 25mm clip, 25 mm clip');
    await press('Save names');

    const saved = http.expectOne(MODEL);
    expect(saved.request.body.aliases).toEqual(['kabelkam', 'wire comb', '25mm clip']);
    saved.flush(detail({ version: 2, aliases: ['25mm clip', 'kabelkam', 'wire comb'] }));
    await settle();

    expect(toastText()).toContain('Other names saved');
    await press('Undo');

    const undone = http.expectOne(MODEL);
    expect(undone.request.body).toMatchObject({ version: 2, aliases: ['kabelkam'] });
    undone.flush(detail({ version: 3 }));
    await settle();
    expect(toastText()).toContain('Undone');
  });

  it('keeps the focus in the dialog when a name is taken off', async () => {
    const remove = async (name: string) => {
      const cross = find(`[aria-label="Remove ${name}"]`);

      cross.focus();
      cross.click();
      await settle();
    };

    const field = find('app-text-field input');

    field.dispatchEvent(
      new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }),
    );
    await settle();
    await remove('kabelkam');
    expect(document.activeElement).toBe(find('[aria-label="Remove cable brush"]'));

    await remove('cable brush');
    expect(document.activeElement).toBe(find('[data-surface-title]'));
  });

  it('keeps the notes and collections that another device changed', async () => {
    await saveAfter(detail({ version: 2, notes: 'Print flat', collections: ['Desk'] }));

    expect(sentBody()).toMatchObject({
      version: 2,
      notes: 'Print flat',
      collections: ['Desk'],
      aliases: ['kabelkam', 'cable brush'],
    });
  });

  it('asks when the names changed on both sides, and saves the answer', async () => {
    find('[aria-label="Remove kabelkam"]').click();
    await saveAfter(detail({ version: 2, aliases: ['comb'], notes: 'Print flat' }));

    expect(dialogText()).toContain('Use mine');
    expect(toastText()).toBe('');

    await press('Use mine');

    expect(sentBody()).toMatchObject({
      version: 2,
      notes: 'Print flat',
      aliases: ['cable brush'],
    });
  });

  it('keeps the typed name when it was closed without an answer and not saved', async () => {
    // As the app does at the start: it offers to open a form again.
    TestBed.inject(UnsavedToast);
    await press('Save names');
    await loseAnswer(http, MODEL);
    await press('Close');
    void TestBed.inject(PendingSaves).lookUpNow();
    await settle();
    http.expectOne((request) => request.url.endsWith('/outcome')).flush({ state: 'closed' });
    await settle();

    expect(toastText()).toContain('Open again');
  });
});
