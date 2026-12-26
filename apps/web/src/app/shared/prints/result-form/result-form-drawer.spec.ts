import {
  attempt,
  button,
  confirm,
  element,
  gramsField,
  openInDrawer,
  outcomes,
  press,
  saves,
  setUpResultForm,
  settle,
  type,
} from './result-form-testing';

setUpResultForm();

function count(text: string): number {
  return element.textContent!.split(text).length - 1;
}

for (const { form, isPhone, back } of [
  { form: 'drawer', isPhone: false, back: 'Close' },
  { form: 'page on a phone', isPhone: true, back: 'Back' },
]) {
  it(`has one title and asks one question before a ${form} closes`, async () => {
    await openInDrawer(confirm, isPhone);

    expect(element.querySelectorAll('[role="dialog"]')).toHaveLength(1);
    expect(element.querySelectorAll('[data-surface-title]')).toHaveLength(1);
    expect(element.querySelectorAll(`[aria-label="${back}"]`)).toHaveLength(1);

    await type('9');
    element.querySelector<HTMLElement>(`[aria-label="${back}"]`)!.click();
    await settle();

    expect(count('Leave without saving?')).toBe(1);
    expect(count('Your result for Test clip isn’t saved.')).toBe(1);
    expect(element.querySelectorAll('[data-surface-keep]')).toHaveLength(1);

    await press('Keep editing');
    expect(gramsField().value).toBe('9');

    element.querySelector<HTMLElement>(`[aria-label="${back}"]`)!.click();
    await settle();
    await press('Discard changes');
    expect(outcomes).toEqual([{ kind: 'later' }]);
  });
}

it('closes at once when nothing was changed', async () => {
  await openInDrawer(confirm);
  await press('Later');

  expect(outcomes).toEqual([{ kind: 'later' }]);
});

it('stays open while it saves, and closes with the result', async () => {
  await openInDrawer({ use: 'change', printId: 'print' });
  await type('9');
  button('Save changes').click();
  await settle();
  element.querySelector<HTMLElement>('[aria-label="Close"]')!.click();
  await settle();

  expect(outcomes).toEqual([]);

  // "What this does" is still being worked out, up to 15 s.
  await settle(16_000);

  const [save] = saves();

  save.flush({ ...attempt, owner_result: 'good', settlement_complete: true, undo_id: 'undo' });
  await settle();

  expect(outcomes).toMatchObject([{ kind: 'saved' }]);
});
