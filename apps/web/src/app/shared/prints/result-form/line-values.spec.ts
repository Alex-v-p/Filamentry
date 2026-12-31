import type { WeighedAnswer } from './answers';
import type { FormLine, UsageLineView } from './api-types';
import { LineSource, lineKeys, lineState, usageLine } from './line-values';

function source(
  server: Partial<FormLine> = {},
  saved: UsageLineView | null = null,
  savedAt: string | null = null,
): LineSource {
  return {
    key: 'spool-a:1',
    server: {
      spool: {
        spool_id: 'spool-a',
        label: 'Black A',
        code: 'B-01',
        material: 'PETG',
        colour_name: 'black',
        colour_hex: '#111111',
      },
      channel: 1,
      shape_not_checked: false,
      waste_missing: false,
      estimate_g: '21.54',
      origin: 'slicer',
      suggested_g: '21.54',
      ...server,
    },
    saved,
    savedAt,
    estimateProvenance: 'simulated',
  };
}

const AT_18_40 = '2026-01-15T17:40:00Z';

const AT_18_12 = '2026-01-15T17:12:00Z';

const UNKNOWN = { isUnknown: true, after: null };

function typed(grams: string, after: string | null = null) {
  return { grams, isUnknown: false, after };
}

function answered(answer: WeighedAnswer, weighedAt = AT_18_40) {
  return { answer, weighedAt };
}

const weighed = {
  weighed_at: AT_18_40,
  effective_weighed_at: AT_18_40,
  net_g: '180',
  seen_running: false,
  first_part_g: '12',
};

it('fills in the estimate for Good only, and brings it back', () => {
  expect(lineState(source(), {}, 'good').grams).toBe('21.54');
  expect(lineState(source(), {}, 'failed').grams).toBe('');
  expect(lineState(source(), {}, 'good').grams).toBe('21.54');
});

it('never overwrites typed grams when the result changes', () => {
  expect(lineState(source(), { amount: typed('9') }, 'good').grams).toBe('9');
  expect(lineState(source(), { amount: typed('9') }, 'failed').grams).toBe('9');
});

it('lets a weighing that measured the print go first, whatever the result', () => {
  const measured = source({ origin: 'measured', suggested_g: '22' });

  expect(lineState(measured, {}, 'failed')).toMatchObject({ grams: '22', note: 'Measured' });
});

it('sends an estimate with the origin the server knows, and typed grams as typed', () => {
  const slicer = source();

  expect(usageLine(lineState(slicer, {}, 'good'), slicer)).toMatchObject({
    grams: '21.54',
    provenance: 'simulated',
  });
  expect(usageLine(lineState(slicer, { amount: typed('9') }, 'good'), slicer)).toMatchObject({
    grams: '9.00',
    provenance: 'manual',
  });
});

it('labels a typed plate estimate without treating it as measured usage', () => {
  const plate = source({ origin: 'typed', provenance: 'predicted' });
  const state = lineState(plate, {}, 'good');

  expect(state.note).toBe('Plate estimate');
  expect(usageLine(state, plate)).toMatchObject({ grams: '21.54', provenance: 'predicted' });
  expect(lineState(plate, {}, 'failed').grams).toBe('');
});

it('sends unknown grams as null, never as 0', () => {
  const line = usageLine(lineState(source(), { amount: UNKNOWN }, 'good'), source());

  expect(line.grams).toBeNull();
});

it('keeps 0 g as an answer', () => {
  const line = usageLine(lineState(source(), { amount: typed('0') }, 'good'), source());

  expect(line.grams).toBe('0.00');
});

it('keeps the estimate, but not a weighing, when another spool is named', () => {
  const measured = source({ origin: 'measured', suggested_g: '22', estimate_g: null });

  expect(lineState(source(), { spool: null }, 'good').grams).toBe('21.54');
  expect(lineState(measured, { spool: null }, 'good').grams).toBe('');
});

it('asks about a weighing before anything is chosen', () => {
  const state = lineState(source({ question: weighed }), {}, 'good');

  expect(state).toMatchObject({ asksWeighing: true, weighed: null });
});

it('chooses "only that" for a weighing while it was seen printing', () => {
  const running = source({ question: { ...weighed, seen_running: true } });

  expect(lineState(running, {}, 'good')).toMatchObject({ weighed: 'no', grams: '' });
});

it('fills in what the weighing measured with "Yes", whatever the result', () => {
  const asked = source({ question: weighed });
  const yes = { weighed: answered('yes') };
  const line = usageLine(lineState(asked, yes, 'good'), asked);

  expect(line).toMatchObject({ after_weigh_in_g: '0', grams: '12.00', provenance: 'measured' });
  expect(lineState(asked, yes, 'failed')).toMatchObject({ grams: '12', note: 'Measured' });
});

it('keeps the estimate with "Yes" when the weighing measured nothing, and typed grams always', () => {
  const rough = source({ question: { ...weighed, first_part_g: null } });
  const asked = source({ question: weighed });
  const typedBefore = { ...typed('9'), asked: AT_18_40 };

  expect(lineState(rough, { weighed: answered('yes') }, 'good').grams).toBe('21.54');
  expect(lineState(asked, { weighed: answered('unknown') }, 'good').grams).toBe('21.54');
  expect(lineState(asked, { weighed: answered('yes'), amount: typedBefore }, 'good').grams).toBe(
    '9',
  );
});

it('adds the first part to what came after it with "No"', () => {
  const asked = source({ question: weighed });
  const line = usageLine(
    lineState(asked, { weighed: answered('no'), amount: typed('6', AT_18_40) }, 'good'),
    asked,
  );

  expect(line).toMatchObject({ after_weigh_in_g: '6.00', grams: '18' });
});

it('keeps the whole print unknown when the first part isn’t known', () => {
  const asked = source({ question: { ...weighed, first_part_g: null } });
  const line = usageLine(
    lineState(asked, { weighed: answered('no'), amount: typed('6', AT_18_40) }, 'good'),
    asked,
  );

  expect(line).toMatchObject({ after_weigh_in_g: '6.00', grams: null });
});

it('treats "Don’t know yet" after a weighing as "I don’t know"', () => {
  const asked = source({ question: weighed });
  const line = usageLine(
    lineState(asked, { weighed: answered('no'), amount: { ...UNKNOWN, after: AT_18_40 } }, 'good'),
    asked,
  );

  expect(line).toMatchObject({ part_after_unknown: true, grams: null, after_weigh_in_g: null });
});

it('never puts grams of the whole print under what came after a weighing', () => {
  const running = source({ question: { ...weighed, seen_running: true } });
  const state = lineState(running, { amount: typed('18') }, 'good');

  expect(state).toMatchObject({ grams: '', leftOut: { grams: '18', after: null } });
});

it('asks again when another weighing takes the place of the one that was answered', () => {
  const asked = source({ question: weighed });
  const yes = lineState(asked, { weighed: answered('yes', AT_18_12) }, 'good');
  const no = lineState(
    asked,
    { weighed: answered('no', AT_18_12), amount: typed('6', AT_18_12) },
    'good',
  );

  expect(yes.weighed).toBeNull();
  expect(no).toMatchObject({ weighed: null, grams: '', leftOut: { grams: '6' } });
});

it('never makes what came after a weighing the whole print once that weighing is undone', () => {
  const answer = { weighed: answered('no'), amount: typed('6', AT_18_40) };

  expect(lineState(source(), answer, 'good')).toMatchObject({
    grams: '',
    isUnknown: false,
    leftOut: { grams: '6', after: AT_18_40 },
  });
});

/** "No, 6 g" on top of 12 g, saved as the whole print. */
const SAVED_AFTER_ONLY: UsageLineView = {
  spool_id: 'spool-a',
  channel: 1,
  grams: '18',
  provenance: 'manual',
  after_weigh_in_g: '6',
  part_after_unknown: false,
};

const AT_18_20 = '2026-01-15T17:20:00Z';

it('keeps a saved answer for the weighing that it was saved after', () => {
  const asked = source({ question: weighed }, SAVED_AFTER_ONLY, AT_18_40);

  expect(lineState(asked, {}, 'good')).toMatchObject({ weighed: 'no', grams: '6' });
});

it('never counts a saved answer for a weighing that came after it', () => {
  const asked = source({ question: weighed }, SAVED_AFTER_ONLY, AT_18_20);

  expect(lineState(asked, {}, 'good')).toMatchObject({
    weighed: null,
    grams: '',
    leftOut: { grams: '6', after: 'earlier' },
  });
  expect(lineState(asked, { weighed: answered('no') }, 'good').grams).toBe('');
});

it('leaves the field empty after an old saved answer, also while seen printing', () => {
  const question = { ...weighed, seen_running: true };
  const asked = source({ question }, SAVED_AFTER_ONLY, AT_18_20);

  expect(lineState(asked, {}, 'good')).toMatchObject({ weighed: 'no', grams: '' });
});

it('shows the whole print of an old "Yes" without filling it in', () => {
  const yes = { ...SAVED_AFTER_ONLY, grams: '21.54', after_weigh_in_g: '0' };
  const asked = source({ question: weighed }, yes, AT_18_20);

  expect(lineState(asked, {}, 'good')).toMatchObject({
    weighed: null,
    grams: '',
    leftOut: { grams: '21.54', after: null },
  });
});

it('empties grams of the whole print when a question comes in, until the answer asks them again', () => {
  const asked = source({ question: weighed });
  const amount = typed('18');

  expect(lineState(asked, { amount }, 'good')).toMatchObject({
    grams: '',
    leftOut: { grams: '18', after: null },
  });
  expect(lineState(asked, { amount, weighed: answered('yes') }, 'good').grams).toBe('18');
  expect(lineState(asked, { amount, weighed: answered('unknown') }, 'good').grams).toBe('18');
  expect(lineState(asked, { amount, weighed: answered('no') }, 'good').grams).toBe('');
});

it('keeps grams that were typed with the question on the screen', () => {
  const asked = source({ question: weighed });
  const amount = { ...typed('18'), asked: AT_18_40 };

  expect(lineState(asked, { amount }, 'good')).toMatchObject({ grams: '18', leftOut: null });
});

it('empties the line of the typed spool after a swap, and keeps its number under it', () => {
  const swapped = source({ in_slot_until: AT_18_12 });

  expect(lineState(swapped, { amount: typed('9') }, 'good')).toMatchObject({
    grams: '',
    leftOut: { grams: '9', after: null },
  });
});

it('fills in an old saved whole print again once the answer asks for that', () => {
  const yes = { ...SAVED_AFTER_ONLY, grams: '21.54', after_weigh_in_g: '0' };
  const asked = source({ question: weighed }, yes, AT_18_20);

  expect(lineState(asked, { weighed: answered('yes') }, 'good').grams).toBe('21.54');
});

it('sends a measured figure as typed for a spool that the owner chose', () => {
  const chosen = { ...source().server.spool!, spool_id: 'spool-c' };
  const own = source();
  const state = lineState(own, { spool: chosen, weighed: answered('yes') }, 'good', weighed);

  expect(state).toMatchObject({ grams: '12', note: 'Measured' });
  expect(usageLine(state, own)).toMatchObject({ grams: '12.00', provenance: 'manual' });
});

it('leaves the field empty when a saved "Yes" becomes "No"', () => {
  const yes = { ...SAVED_AFTER_ONLY, grams: '21.54', after_weigh_in_g: '0' };
  const asked = source({ question: weighed }, yes, AT_18_40);

  expect(lineState(asked, { weighed: answered('no') }, 'good').grams).toBe('');
});

it('shows the saved whole-print grams when a changed end puts the weighing inside the print', () => {
  const saved = { ...SAVED_AFTER_ONLY, grams: '44', after_weigh_in_g: null };
  const before = source({}, saved, AT_18_40);

  expect(lineState(before, {}, 'good', weighed, false, 'no')).toMatchObject({
    weighed: 'no',
    grams: '',
    leftOut: { grams: '44', after: null },
  });
});

it('names what was saved for after a weighing when the line gets another spool', () => {
  const atLeast = source({}, { ...SAVED_AFTER_ONLY, grams: null }, AT_18_40);

  expect(lineState(atLeast, { spool: null }, 'good')).toMatchObject({
    grams: '',
    isUnknown: false,
    leftOut: { grams: '6', after: 'earlier' },
  });
});

it('gives every line a key of its own, the same after reading them again', () => {
  const places = [
    { spoolId: null, channel: null },
    { spoolId: 'spool-a', channel: 1 },
    { spoolId: null, channel: null },
  ];
  const keys = lineKeys(places);

  expect(new Set(keys).size).toBe(3);
  expect(lineKeys(places)).toEqual(keys);
});

it('round trips thousandths without grouping, including comma entry and saved zero', () => {
  for (const text of ['12.345', '12,345']) {
    const line = lineState(source(), { amount: typed(text) }, 'good');
    expect(usageLine(line, source()).grams).toBe('12.345');
  }
  for (const amount of ['0', '12.345', '12345']) {
    const measured = source({ origin: 'measured', suggested_g: amount });
    const line = lineState(measured, {}, 'failed');
    expect(line.grams).toBe(amount);
    expect(usageLine(line, measured).grams).toBe(amount.includes('.') ? amount : amount + '.00');
  }
});

it('keeps the total open around a weighing without demanding a timing decision', () => {
  const asked = source({ question: weighed });
  const state = lineState(asked, {}, 'failed');
  // Final phone rule, “not answered: the field is absent from the request”.
  expect(usageLine(state, asked)).toStrictEqual({
    spool_id: 'spool-a',
    channel: 1,
    grams: null,
    provenance: 'manual',
  });
});

it('keeps entered use ahead of a later measurement and clears an inherited failure estimate', () => {
  const saved = { ...SAVED_AFTER_ONLY, grams: '12.345', after_weigh_in_g: null };
  const actual = source({ origin: 'measured', suggested_g: '30' }, saved);
  expect(lineState(actual, {}, 'failed').grams).toBe('12.345');
  const estimated = source({}, { ...saved, provenance: 'slicer' });
  expect(lineState(estimated, {}, 'failed').grams).toBe('');
  expect(lineState(estimated, {}, 'good').grams).toBe('12.345');
});

it.each(['0', '6', null])('keeps a saved split (%s) ahead of the untimed default', (after) => {
  const question = { ...weighed, counted_after: true };
  const old = source(
    { question },
    { ...SAVED_AFTER_ONLY, after_weigh_in_g: after, part_after_unknown: after === null },
    AT_18_40,
  );
  const state = lineState(old, {}, 'good', question);
  expect(state.countedAfter).toBeUndefined();
  expect(usageLine(state, old)).toMatchObject({ part_after_unknown: after === null });
  const sent = usageLine(state, old).after_weigh_in_g;
  expect(sent == null ? null : Number(sent)).toBe(after === null ? null : Number(after));
});

it('retains the slicer provenance when only the after-weighing amount is blank', () => {
  const saved = { ...SAVED_AFTER_ONLY, after_weigh_in_g: null, provenance: 'slicer' as const };
  const old = source({}, saved, AT_18_40);
  const state = lineState(old, {}, 'good', weighed, false, 'no');
  expect(usageLine(state, old)).toMatchObject({
    grams: '18',
    part_after_unknown: true,
    provenance: 'slicer',
  });
});
