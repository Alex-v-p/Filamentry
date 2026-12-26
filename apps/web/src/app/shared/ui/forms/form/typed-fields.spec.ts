import { of } from 'rxjs';

import { isKeptSave } from '../../../../core/saves/kept-save';
import { closedForm, keptSaveOf, UnsettledForm } from './closed-form';
import { EditFormOptions } from './edit-form-types';

interface Model {
  name: string;
  notes: string;
  code: string;
  photos: File[];
}

const START: Model = { name: 'Cable comb', notes: 'Old', code: '', photos: [] };

const TYPED: Model = {
  name: 'Cable comb',
  notes: '',
  code: '123456',
  photos: [new File(['x'], 'front.jpg')],
};

function options(extra: Partial<EditFormOptions<Model, null>> = {}): EditFormOptions<Model, null> {
  return {
    id: 'edit-model-12',
    item: { noun: 'model', id: 12 },
    record: { values: START, version: 1 },
    fields: {
      name: { label: 'Name', noun: 'the name' },
      notes: { label: 'Description', noun: 'the description' },
      code: { label: 'Setup code', noun: 'the code', secret: true },
      photos: { label: 'Pictures', noun: 'the pictures' },
    },
    send: () => of(null),
    readStored: () => of(null),
    whenClosed: {
      name: () => 'Cable comb',
      about: 'Model',
      reopen: () => undefined,
      saved: () => undefined,
    },
    ...extra,
  };
}

const FORM: UnsettledForm<Model, null> = {
  values: TYPED,
  base: { values: START, version: 1 },
  answered: null,
  missing: [],
  keys: { root: 'key', ended: [] },
  open: null,
  problem: null,
};

const typedOf = (given = options()) => closedForm(given, FORM, null, () => undefined).changes;

describe('the typed text of a closed form', () => {
  it('has only what changed, files by name, and no secret', () => {
    expect(typedOf()).toEqual([
      { label: 'Description', text: '' },
      { label: 'Pictures', text: 'front.jpg' },
    ]);
  });

  it('tells a group in its own words, unless that would show a secret', () => {
    const show = ({ name, notes }: Model) => `${name}: ${notes || 'no notes'}`;
    const grouped = (keys: (keyof Model)[]) =>
      options({ groups: [{ keys, label: 'Card', noun: 'the card', show }] });

    expect(typedOf(grouped(['name', 'notes']))).toEqual([
      { label: 'Card', text: 'Cable comb: no notes' },
      { label: 'Pictures', text: 'front.jpg' },
    ]);
    expect(typedOf(grouped(['notes', 'code']))).toEqual(typedOf());
  });

  it('leaves out a chosen file that has no name', () => {
    const values = { ...TYPED, photos: [new Blob(['x']) as File] };
    const closed = closedForm(options(), { ...FORM, values }, null, () => undefined);

    expect(closed.changes).toEqual([{ label: 'Description', text: '' }]);
  });

  it('is empty for a form that keeps nothing', () => {
    expect(typedOf(options({ keepsNothing: true }))).toEqual([]);
  });

  it('survives a reload with the record it is about', () => {
    const kept: unknown = JSON.parse(JSON.stringify(keptSaveOf(options(), FORM, '/models/12')));

    expect(isKeptSave(kept)).toBe(true);
    expect(kept).toMatchObject({
      item: { noun: 'model', id: 12 },
      changes: [{ label: 'Description', text: '' }],
    });
    expect(JSON.stringify(kept)).not.toMatch(/123456|front\.jpg/);
    expect(isKeptSave({ ...(kept as object), changes: [{ label: 'Name' }] })).toBe(false);
  });
});
