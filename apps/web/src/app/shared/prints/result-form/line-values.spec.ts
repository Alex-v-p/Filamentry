import type { WeighedAnswer } from './answers';
import type { FormLine, UsageLineView } from './api-types';
import { LineSource, lineKeys, lineState, usageLine } from './line-values';

function source(server: Partial<FormLine> = {}, saved: UsageLineView | null = null): LineSource {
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

it('says that nothing came after a weighing with "Yes"', () => {
  const asked = source({ question: weighed });
  const line = usageLine(lineState(asked, { weighed: answered('yes') }, 'good'), asked);

  expect(line).toMatchObject({ after_weigh_in_g: '0', grams: '21.54' });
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
