import { afterEach, describe, expect, it } from 'vitest';

import { forgetKeptSaves } from '../../../core/saves/save-testing';
import {
  choose,
  field,
  openStore,
  pageOf,
  press,
  revisionOf,
  settle,
  type,
} from '../testing/model-testing';
import { openFit } from './fit-drawer';

const SAVE_URL = '/api/v1/library/revisions/a/fit';

async function openFitOfA(revisions = [revisionOf('b', { status: 'fits' }), revisionOf('a')]) {
  const opened = await openStore(pageOf({}, revisions));

  openFit(opened.surfaces, { store: opened.store, revisionId: 'a' });
  await settle();

  return opened;
}

describe('"Did it fit?"', () => {
  afterEach(() => {
    forgetKeptSaves();
    document.body.replaceChildren();
  });

  it('keeps the note and the sizes when the page is read again', async () => {
    const { element, readAgain } = await openFitOfA();

    await press(element(), 'Fits');
    await type(element(), 'Note', 'Snug');
    await type(element(), 'Width', '25.1');
    await readAgain(pageOf({}, [revisionOf('b'), revisionOf('a', { version: 2, note: 'Phone' })]));

    expect(field(element(), 'Note').value).toBe('Snug');
    expect(field(element(), 'Width').value).toBe('25.1');
  });

  it('leaves the revision in use alone unless the box is ticked', async () => {
    const { element, request } = await openFitOfA();

    await press(element(), 'Fits');
    await press(element(), 'Save result');

    expect(request(SAVE_URL, 'PUT').request.body).toMatchObject({
      verdict: 'fit_confirmed',
      use_now: false,
    });
  });

  it('sends the ticked box', async () => {
    const { element, request } = await openFitOfA();

    await press(element(), 'Fits');
    await choose(element(), 'Use revision a from now on');
    await press(element(), 'Save result');

    expect(request(SAVE_URL, 'PUT').request.body.use_now).toBe(true);
  });
});
