import { afterEach, describe, expect, it } from 'vitest';

import { forgetKeptSaves } from '../../../core/saves/save-testing';
import {
  PAGE_URL,
  button,
  field,
  loseAnswer,
  openStore,
  pageOf,
  press,
  refuse,
  settle,
  type,
} from '../testing/model-testing';
import { openEditModel } from './edit-drawer';

const SAVE_URL = '/api/v1/library/models/m1/details';

const TAGS_URL = '/api/v1/library/tags';

async function openEdit(page = pageOf()) {
  const opened = await openStore(page);
  const open = async () => {
    openEditModel(opened.surfaces, { store: opened.store });
    await settle();
    opened.http.match(TAGS_URL).forEach((request) => request.flush({ tags: [] }));
    await settle();
  };

  await open();

  return { ...opened, open, save: () => press(opened.element(), 'Save changes') };
}

describe('Edit', () => {
  afterEach(() => {
    forgetKeptSaves();
    document.body.replaceChildren();
  });

  it('closes an unchanged edit with one tap and no write', async () => {
    const { http, isOpen, save } = await openEdit();

    await save();

    expect(isOpen()).toBe(false);
    http.expectNone({ url: SAVE_URL, method: 'PUT' });
  });

  it('keeps the stored model name when the name is cleared while editing another field', async () => {
    const { element, request, save } = await openEdit();

    await type(element(), 'Name', '   ');
    await type(element(), 'Notes', 'Push the collar in');
    await save();

    expect(request(SAVE_URL, 'PUT').request.body).toMatchObject({
      name: 'Sleeve',
      notes: 'Push the collar in',
    });
  });

  it('keeps what is typed when the page is read again', async () => {
    const { element, readAgain } = await openEdit();

    await type(element(), 'Notes', 'Push the collar in');
    await readAgain(pageOf({ version: 2, name: 'Split sleeve' }));

    expect(field(element(), 'Notes').value).toBe('Push the collar in');
  });

  it('keeps every character after a refusal, and saves it the next time', async () => {
    const { element, isOpen, request, save } = await openEdit();

    await type(element(), 'Notes', 'Push the collar in');
    await save();
    refuse(request(SAVE_URL, 'PUT'), 'server_busy', 422);
    await settle();

    expect(field(element(), 'Notes').value).toBe('Push the collar in');

    await save();
    request(SAVE_URL, 'PUT').flush({ id: 'm1', event_id: null });
    await settle();
    expect(isOpen()).toBe(false);
  });

  it('takes over what only the other device changed, and says so to the server', async () => {
    const { element, answer, request, save } = await openEdit();

    await type(element(), 'Name', 'Split sleeve');
    await save();
    refuse(request(SAVE_URL, 'PUT'), 'changed_elsewhere');
    await settle();
    await answer(PAGE_URL, pageOf({ version: 2, basis: 'basis-2', notes: 'From the phone' }));

    expect(request(SAVE_URL, 'PUT').request.body).toMatchObject({
      basis: 'basis-2',
      name: 'Split sleeve',
      notes: 'From the phone',
    });
  });

  it('asks when both devices changed the same field', async () => {
    const { element, answer, http, request, save } = await openEdit();

    await type(element(), 'Notes', 'Mine');
    await save();
    refuse(request(SAVE_URL, 'PUT'), 'changed_elsewhere');
    await settle();
    await answer(PAGE_URL, pageOf({ version: 2, basis: 'basis-2', notes: 'Theirs' }));

    expect(element().textContent).toContain('Theirs');
    http.expectNone({ url: SAVE_URL, method: 'PUT' });
  });

  it('closes when the owner keeps the values of the other device', async () => {
    const { element, isOpen, answer, request, save } = await openEdit();

    await type(element(), 'Notes', 'Mine');
    await save();
    refuse(request(SAVE_URL, 'PUT'), 'changed_elsewhere');
    await settle();
    await answer(PAGE_URL, pageOf({ version: 2, basis: 'basis-2', notes: 'Theirs' }));
    await press(element(), 'Use the other');
    request(SAVE_URL, 'PUT').flush({ id: 'm1', event_id: null });
    await settle();

    expect(isOpen()).toBe(false);
  });

  it('brings the typed text back after no answer, and overwrites nothing from elsewhere', async () => {
    const { element, close, http, lookUp, open, readAgain, request, answer, save } =
      await openEdit();

    await type(element(), 'Notes', 'Mine');
    await save();
    loseAnswer(request(SAVE_URL, 'PUT'));
    await settle();
    close();
    await settle();

    // Meanwhile the phone changes the same notes, and the page shows that.
    await readAgain(pageOf({ version: 2, basis: 'basis-2', notes: 'Theirs' }));
    await lookUp({ state: 'closed' });
    await open();

    expect(field(element(), 'Notes').value).toBe('Mine');

    await save();

    const sent = request(SAVE_URL, 'PUT');

    // From before the change of the phone: only then can the server see that it is older.
    expect(sent.request.body.basis).toBe('basis-1');
    refuse(sent, 'changed_elsewhere');
    await settle();
    await answer(PAGE_URL, pageOf({ version: 2, basis: 'basis-2', notes: 'Theirs' }));

    expect(element().textContent).toContain('Theirs');
    http.expectNone({ url: SAVE_URL, method: 'PUT' });
  });

  it('keeps a licence that is not in the list as text', async () => {
    const { element } = await openEdit(pageOf({ licence: 'Free at home' }));

    expect(field(element(), 'Licence text').value).toBe('Free at home');
  });

  it('keeps the typed text to copy when the model was deleted elsewhere', async () => {
    const { element, findDeleted } = await openEdit();

    await type(element(), 'Notes', 'Push the collar in');
    await findDeleted();

    expect(field(element(), 'Notes').value).toBe('Push the collar in');
    expect(button(element(), 'Copy my text')).toBeDefined();
    expect(button(element(), 'Save changes')).toBeUndefined();
  });

  it('closes without typed text when the model was deleted elsewhere', async () => {
    const { findDeleted, isOpen } = await openEdit();

    await findDeleted();

    expect(isOpen()).toBe(false);
  });

  it('keeps a typed link when another device added links meanwhile', async () => {
    const { element, answer, request, save } = await openEdit();
    const typed = 'https://example.com/mine';
    const links = ['one', 'two'].map((id) => ({
      id,
      url: `https://example.com/${id}`,
      label: null,
      version_text: null,
      not_working_since: null,
      created_at: '2026-01-12T12:00:00Z',
    }));

    await type(element(), 'Source link', typed);
    await save();
    refuse(request(SAVE_URL, 'PUT'), 'changed_elsewhere');
    await settle();
    await answer(PAGE_URL, pageOf({ version: 2, basis: 'basis-2', links }));

    const sent = request(SAVE_URL, 'PUT');

    expect(sent.request.body.link).toBe(typed);
    refuse(sent, 'several_links');
    await settle();
    expect(field(element(), 'Source link').value).toBe(typed);
    expect(element().textContent).toContain('Why: several_links.');
  });

  it('saves another field when a stored text is longer than the form allows', async () => {
    const description = 'a'.repeat(600);
    const { element, request, save } = await openEdit(pageOf({ description }));

    await type(element(), 'Notes', 'Mine');
    await save();

    expect(request(SAVE_URL, 'PUT').request.body).toMatchObject({ description, notes: 'Mine' });
  });
});
