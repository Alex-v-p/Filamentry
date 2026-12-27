import type { components } from '../../../core/api/generated/api';
import type { StoredLibrary } from './device-storage';
import { ANY_FILAMENT, KeptFacts, filamentKey, withFits, withGrams } from './kept-facts';
import { model, question } from './library-testing';
import { offlineView } from './offline-view';

type Schemas = components['schemas'];

const comb = model({ id: 'comb', name: 'Cable comb' });

const hook = model({ id: 'hook', name: 'Hook' });

const two = model({
  id: 'two',
  name: 'Two colours',
  filaments: [
    { material: 'PETG', colour_name: 'Black', colour_hex: null },
    { material: 'PLA', colour_name: 'White', colour_hex: null },
  ],
});

const verdict = (id: string, state: Schemas['MaterialState']): Schemas['MaterialVerdict'] => ({
  model_id: id,
  state,
  plates_total: 1,
  distinct_plates: 1,
  plates_fitting: null,
  left_out_optional: [],
  other_spool_has_enough: false,
  colour_change_waste_missing: false,
});

const fitRow = (id: string, state: Schemas['MaterialState']) =>
  ({ model: { id }, verdict: verdict(id, state) }) as Schemas['FitRow'];

const gramRow = (id: string, grams: string | null, changes: Partial<Schemas['GramRow']> = {}) =>
  ({
    model: { id },
    grams,
    material: null,
    colour_name: null,
    plates_total: 1,
    more_matching_plates: 0,
    on_spools: verdict(id, 'fits'),
    ...changes,
  }) as Schemas['GramRow'];

const grams = (matches: Schemas['GramRow'][], noEstimate: Schemas['GramRow'][] = []) => ({
  matches,
  no_estimate: noEstimate,
  material_unknown: [],
});

const copy = (facts: KeptFacts): StoredLibrary => ({
  models: [comb, hook, two],
  contents: null,
  tags: {},
  savedAt: 0,
  facts,
});

const ids = (rows: { model: { id: string } }[]) => rows.map((row) => row.model.id);

describe('the library without a connection', () => {
  const answer = (rows: Schemas['FitRow'][]) => ({
    fits: rows.filter((row) => row.verdict.state === 'fits'),
    cannot_judge: [],
    does_not_fit: rows.filter((row) => row.verdict.state === 'does_not_fit'),
  });

  it('keeps one answer per choice of "Fits"', () => {
    const facts = withFits({}, 'free:false', answer([fitRow('comb', 'fits')]), 1);

    const loaded = offlineView(copy(facts), question({ fits: 'free', loaded: true }));

    expect(loaded.missing).toEqual({ fits: '', loaded: false });
    expect(loaded.models).toEqual([]);
  });

  it('puts a model that no kept answer has under "Can’t tell", with the oldest time', () => {
    const first = withFits({}, 'free:false', answer([fitRow('comb', 'fits')]), 100);
    const facts = withFits(first, 'free:false', answer([fitRow('hook', 'does_not_fit')]), 200);

    const view = offlineView(copy(facts), question({ fits: 'free' }));

    expect(ids(view.fits!.fits)).toEqual(['comb']);
    expect(ids(view.fits!.does_not_fit)).toEqual(['hook']);
    expect(view.fits!.cannot_judge.map((row) => [row.model.id, row.isUnchecked])).toEqual([
      ['two', true],
    ]);
    expect(view.filamentAt).toBe(100);
  });

  it('narrows a kept answer by the search words', () => {
    const rows = [fitRow('comb', 'fits'), fitRow('hook', 'fits')];
    const facts = withFits({}, 'free:false', answer(rows), 1);

    const view = offlineView(copy(facts), question({ fits: 'free', q: 'hook' }));

    expect(ids(view.fits!.fits)).toEqual(['hook']);
    expect(view.fits!.cannot_judge).toEqual([]);
  });

  it('matches a weight limit on the kept figures, without the word of the spools', () => {
    const rows = grams(
      [gramRow('comb', '49.99'), gramRow('hook', '50.00')],
      [gramRow('two', null)],
    );
    const facts = withGrams({}, ANY_FILAMENT, rows, '10000', true);

    const view = offlineView(copy(facts), question({ maxg: '50' }));

    expect(ids(view.grams!.matches)).toEqual(['comb']);
    expect(view.grams!.matches[0].on_spools).toBeNull();
    expect(ids(view.grams!.no_estimate)).toEqual(['two']);
  });

  const planned: Schemas['GramRow']['planned'] = {
    plate_id: 'plate-1',
    planned_run_id: 'run-1',
    starts_at: '2026-01-15T18:16:00Z',
    is_tentative: false,
    reserved_g: '27',
  };

  it('keeps nothing about the plan with a gram row', () => {
    const facts = withGrams({}, ANY_FILAMENT, grams([gramRow('comb', '5', { planned })]), '50');

    expect(facts.grams![ANY_FILAMENT]['comb'].row.planned).toBeNull();
  });

  it('says nothing about a plan that an older copy still holds', () => {
    const row = gramRow('comb', '5', { planned });
    const facts: KeptFacts = {
      grams: { [ANY_FILAMENT]: { comb: { section: 'matches', row, limit: '50' } } },
    };

    const view = offlineView(copy(facts), question({ maxg: '50' }));

    expect(view.grams!.matches[0].planned).toBeNull();
  });

  it('never takes the figure of a plate in another or an unnamed filament', () => {
    const all = grams([gramRow('comb', '5', { colour_name: 'Black' }), gramRow('two', '5')]);
    const facts = withGrams({}, ANY_FILAMENT, all, '10000', true);

    const view = offlineView(copy(facts), question({ maxg: '50', colour: ['Black'] }));

    expect(ids(view.grams!.matches)).toEqual(['comb']);
    expect(ids(view.unchecked)).toContain('two');

    const chosen = withGrams(facts, filamentKey([], ['Black']), grams([gramRow('two', '7')]), '50');
    const later = offlineView(copy(chosen), question({ maxg: '50', colour: ['Black'] }));

    expect(ids(later.grams!.matches)).toEqual(['comb', 'two']);
  });

  /** A row of a model with several plates: `under` of them were under the asked limit. */
  const plates = (id: string, smallest: string, total: number, under: number) => ({
    ...gramRow(id, smallest),
    plates_total: total,
    more_matching_plates: under - 1,
  });

  it('gives the count of matching plates only for the limit it was counted for', () => {
    const facts = withGrams({}, ANY_FILAMENT, grams([plates('comb', '5', 12, 3)]), '50', true);
    const more = (maxg: string) =>
      offlineView(copy(facts), question({ maxg })).grams!.matches[0].more_matching_plates;

    expect(more('50')).toBe(2);
    expect(more('20')).toBe(0);
    expect(more('100')).toBe(0);
  });

  it('can’t tell above the limit while another plate may have no estimate', () => {
    const rows = grams([plates('comb', '60', 2, 1), plates('hook', '60', 2, 2)]);
    const facts = withGrams({}, ANY_FILAMENT, rows, '10000', true);

    const view = offlineView(copy(facts), question({ maxg: '50' }));

    expect(view.grams!.matches).toEqual([]);
    expect(ids(view.unchecked)).toContain('comb');
    expect(ids(view.unchecked)).not.toContain('hook');
  });

  it('keeps "Material unknown" with a material filter', () => {
    const plain = model({
      id: 'plain',
      filaments: [{ material: null, colour_name: null, colour_hex: null }],
    });
    const pla = model({
      id: 'pla',
      filaments: [{ material: 'PLA', colour_name: 'White', colour_hex: null }],
    });
    const other = gramRow('pla', '5', { material: 'PLA', colour_name: 'White' });
    const any = withGrams({}, ANY_FILAMENT, grams([other]), '10000', true);
    const answered = { ...grams([]), material_unknown: [gramRow('plain', '5')] };
    const facts = withGrams(any, filamentKey(['PETG'], []), answered, '50');
    const stored = { ...copy(facts), models: [plain, pla] };

    const view = offlineView(stored, question({ maxg: '50', material: ['PETG'] }));

    expect(ids(view.grams!.material_unknown)).toEqual(['plain']);
    expect(view.grams!.matches).toEqual([]);
    expect(view.unchecked).toEqual([]);
  });

  it('doesn’t use "No estimate yet" for a higher limit than it was asked for', () => {
    const all = withGrams({}, ANY_FILAMENT, grams([gramRow('comb', '60')]), '10000', true);
    const unknown = grams([], [gramRow('comb', null)]);
    const facts = withGrams(all, ANY_FILAMENT, unknown, '50');

    const view = offlineView(copy(facts), question({ maxg: '100' }));

    expect(ids(view.grams!.matches)).toEqual(['comb']);
    expect(view.grams!.no_estimate).toEqual([]);
  });

  it('can’t tell from "No estimate yet" alone once the limit is raised', () => {
    const facts = withGrams({}, ANY_FILAMENT, grams([], [gramRow('comb', null)]), '50');

    const view = offlineView(copy(facts), question({ maxg: '100' }));

    expect(view.grams!.no_estimate).toEqual([]);
    expect(ids(view.unchecked)).toContain('comb');
  });

  it('puts a plate that doesn’t name the chosen material under "Material unknown"', () => {
    const all = grams([gramRow('comb', '5', { colour_name: 'Black' })]);
    const facts = withGrams({}, ANY_FILAMENT, all, '10000', true);

    const view = offlineView(copy(facts), question({ maxg: '50', material: ['PETG'] }));

    expect(ids(view.grams!.material_unknown)).toEqual(['comb']);
    expect(view.grams!.matches).toEqual([]);
  });

  it('can’t tell the material from the smallest of two plates', () => {
    const all = grams([gramRow('comb', '5', { colour_name: 'Black', plates_total: 2 })]);
    const facts = withGrams({}, ANY_FILAMENT, all, '10000', true);

    const view = offlineView(copy(facts), question({ maxg: '50', material: ['PETG'] }));

    expect(view.grams!.material_unknown).toEqual([]);
    expect(ids(view.unchecked)).toContain('comb');
  });

  it('forgets a chosen filament’s row once the library says something else', () => {
    const petg = { material: 'PETG', colour_name: 'Black' };
    const rows = grams([gramRow('comb', '60', petg), gramRow('hook', '60', petg)]);
    const before = withGrams({}, ANY_FILAMENT, rows, '10000', true);
    const chosen = withGrams(before, filamentKey(['PETG'], []), rows, '100');
    const later = grams([gramRow('hook', '60', petg)], [gramRow('comb', null)]);

    const facts = withGrams(chosen, ANY_FILAMENT, later, '10000', true);

    expect(Object.keys(facts.grams![filamentKey(['PETG'], [])])).toEqual(['hook']);
  });

  it('drops a model only when its only plate is of another filament', () => {
    const pla = { material: 'PLA', colour_name: 'White' };
    const rows = [gramRow('comb', '5', pla), gramRow('hook', '5', { ...pla, plates_total: 2 })];
    const facts = withGrams({}, ANY_FILAMENT, grams(rows), '10000', true);

    const view = offlineView(copy(facts), question({ maxg: '50', material: ['PETG'] }));

    expect(ids(view.unchecked)).not.toContain('comb');
    expect(ids(view.unchecked)).toContain('hook');
  });

  it('needs a connection for figures that were never kept', () => {
    expect(offlineView(copy({}), question({ maxg: '50' })).missing).toEqual({ maxg: '' });
    expect(offlineView(copy({}), question({ estimate: ['none'] })).missing).toEqual({
      estimate: [],
    });
  });

  it('answers the estimate filter from the kept choices', () => {
    const facts = { estimates: { none: ['hook'] } };

    const view = offlineView(copy(facts), question({ estimate: ['none'] }));

    expect(view.models.map((one) => one.id)).toEqual(['hook']);
  });
});
