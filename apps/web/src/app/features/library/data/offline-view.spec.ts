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
  plates_fitting: null,
  left_out_optional: [],
  other_spool_has_enough: false,
  colour_change_waste_missing: false,
});

const fitRow = (id: string, state: Schemas['MaterialState']) =>
  ({ model: { id }, verdict: verdict(id, state) }) as Schemas['FitRow'];

const gramRow = (id: string, grams: string | null) =>
  ({ model: { id }, grams, on_spools: verdict(id, 'fits') }) as Schemas['GramRow'];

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
    const facts = withGrams({}, ANY_FILAMENT, rows, true);

    const view = offlineView(copy(facts), question({ maxg: '50' }));

    expect(ids(view.grams!.matches)).toEqual(['comb']);
    expect(view.grams!.matches[0].on_spools).toBeNull();
    expect(ids(view.grams!.no_estimate)).toEqual(['two']);
  });

  it('never takes the figure of another filament for a model with two', () => {
    const all = grams([gramRow('comb', '5'), gramRow('two', '5')]);
    const facts = withGrams({}, ANY_FILAMENT, all, true);

    const view = offlineView(copy(facts), question({ maxg: '50', colour: ['Black'] }));

    expect(ids(view.grams!.matches)).toEqual(['comb']);
    expect(ids(view.unchecked)).toContain('two');

    const chosen = withGrams(facts, filamentKey([], ['Black']), grams([gramRow('two', '7')]));
    const later = offlineView(copy(chosen), question({ maxg: '50', colour: ['Black'] }));

    expect(ids(later.grams!.matches)).toEqual(['comb', 'two']);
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
