import { HttpTestingController } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { cleanUpPage, find, openPanes, settle } from '../../../shared/ui/surface/surface-testing';
import { model } from '../data/library-testing';
import { TagDialog } from '../tags/tag-dialog';
import {
  answer,
  bulkAnswer,
  dialogText,
  press,
  setUpOrganise,
  toastText,
  type,
} from './organise-testing';

const TAGS = '/api/v1/library/bulk/tags';

const models = ['comb', 'hook', 'rail'].map((id) => model({ id, name: id }));

describe('changing the tags of several models', () => {
  let http: HttpTestingController;

  beforeEach(async () => {
    sessionStorage.clear();
    http = await setUpOrganise();
  });

  afterEach(cleanUpPage);

  async function openAndAdd(word: string): Promise<void> {
    TestBed.inject(TagDialog).open(
      models.map((one) => one.id),
      find('#opener'),
      models,
    );
    await answer(http, '/api/v1/library/tags', { tags: [], suggestions_waiting: 0 });
    await type('input[role=combobox]', word);
    await press('Save tags');
  }

  async function addToAllButRail(): Promise<void> {
    await openAndAdd('workshop');
    await answer(
      http,
      TAGS,
      bulkAnswer([{ id: 'comb' }, { id: 'hook' }, { id: 'rail', refusal: 'database_busy' }]),
    );
  }

  it('shows only the dialog while a model isn’t done, and the message once it is left', async () => {
    await addToAllButRail();

    expect(dialogText()).toContain('rail');
    expect(toastText()).toBe('');

    await press('Leave it');
    await settle();

    expect(toastText()).toContain('2 models tagged');
  });

  it('tries only the failed one again, then counts and undoes every try at once', async () => {
    await addToAllButRail();
    await press('Try again for 1');
    await settle();

    const second = http.expectOne(TAGS);

    expect(second.request.body).toEqual({ model_ids: ['rail'], add: ['workshop'], remove: [] });
    expect(toastText()).toBe('');

    second.flush({ ...bulkAnswer([{ id: 'rail' }]), event_id: 'event-2' });
    await settle();

    expect(toastText()).toContain('3 models tagged');

    await press('Undo');

    expect(http.expectOne('/api/v1/library/undo').request.body).toEqual({
      event_ids: ['event-1', 'event-2'],
    });
  });

  it('claims no change when nothing changed', async () => {
    await openAndAdd('cable');
    await answer(
      http,
      TAGS,
      bulkAnswer(
        models.map((one) => ({ id: one.id })),
        0,
      ),
    );

    expect(toastText()).toBe('');
    expect(openPanes()).toHaveLength(0);
  });

  it.each(['Enter', 'comma', 'paste'])('keeps a too long tag after %s', async (how) => {
    const long = 'x'.repeat(41);

    TestBed.inject(TagDialog).open(['comb'], find('#opener'), models);
    await answer(http, '/api/v1/library/tags', { tags: [], suggestions_waiting: 0 });

    const typed = { Enter: long, comma: `${long},`, paste: `a, ${long}, b` }[how]!;

    await type('input[role=combobox]', typed);

    if (how === 'Enter') {
      find('input[role=combobox]').dispatchEvent(
        new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }),
      );
      await settle();
    }

    const field = find('input[role=combobox]') as HTMLInputElement;

    expect(field.value).toContain(long);
    expect(dialogText()).toContain('A tag has at most 40 characters.');

    if (how === 'paste') {
      // The words that fit are added, and the one after the long one stays in the field.
      expect(field.value).toBe(`${long}, b`);
      expect(dialogText()).toContain('new');
    }
  });

  it('adds a tag that was crossed off and then typed again', async () => {
    const tagged = [model({ id: 'comb', name: 'comb', tags: ['workshop'] })];

    TestBed.inject(TagDialog).open(['comb'], find('#opener'), tagged);
    await answer(http, '/api/v1/library/tags', { tags: [], suggestions_waiting: 0 });
    find('[aria-label="Remove workshop"]').click();
    await settle();
    await type('input[role=combobox]', 'Workshop');
    await press('Save tags');

    expect(http.expectOne(TAGS).request.body).toEqual({
      model_ids: ['comb'],
      add: ['Workshop'],
      remove: [],
    });
  });

  it('keeps the typed tag after the server refused to save', async () => {
    await openAndAdd('workshop');
    await answer(
      http,
      TAGS,
      { code: 'disk_full', detail: 'The server’s disk is full.', status: 507, about_key: true },
      507,
    );

    expect(dialogText()).toContain('isn’t saved');
    expect((find('input[role=combobox]') as HTMLInputElement).value).toBe('workshop');
  });
});
