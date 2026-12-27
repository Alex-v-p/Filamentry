import { afterEach, describe, expect, it } from 'vitest';

import { forgetKeptSaves } from '../../../core/saves/save-testing';
import type { TagView } from '../data/model-types';
import { PAGE_URL, openStore, pageOf, press, refuse, settle, type } from '../testing/model-testing';
import { openTagDialog } from './tag-dialog';
import { withTag, withoutTag } from './tag-rules';

const SAVE_URL = '/api/v1/library/models/m1/details';

const tag = (name: string, state: TagView['state'] = 'manual'): TagView => ({
  tag: name,
  state,
  proposal_id: null,
  origin: null,
  applied_by: null,
});

afterEach(() => {
  forgetKeptSaves();
  document.body.replaceChildren();
});

describe('changing a tag on one model', () => {
  it('replaces it in its place and leaves a change from elsewhere alone', async () => {
    const tags = [tag('25 mm'), tag('PETG')];
    const { element, answer, request, store, surfaces } = await openStore(pageOf({ tags }));

    openTagDialog(surfaces, { store, tag: '25 mm' }, document.body);
    await settle();
    await type(element(), 'Tag', '25 mm hole');
    await press(element(), 'Save');

    const first = request(SAVE_URL, 'PUT');

    expect(first.request.body.tags).toEqual(['25 mm hole', 'PETG']);
    refuse(first, 'changed_elsewhere');
    await settle();
    await answer(
      PAGE_URL,
      pageOf({ version: 2, basis: 'basis-2', notes: 'Phone', tags: [...tags, tag('wall')] }),
    );

    expect(request(SAVE_URL, 'PUT').request.body).toMatchObject({
      basis: 'basis-2',
      notes: 'Phone',
      tags: ['25 mm hole', 'PETG', 'wall'],
    });
  });
});

describe('the tags that show before the server answers', () => {
  it('turns a suggestion into a tag instead of adding it twice', () => {
    const shown = withTag([tag('cable', 'suggested')], 'Cable ');

    expect(shown).toEqual([tag('cable')]);
  });

  it('takes one away whatever its capitals', () => {
    expect(withoutTag([tag('PETG'), tag('wall')], 'petg')).toEqual([tag('wall')]);
  });
});
