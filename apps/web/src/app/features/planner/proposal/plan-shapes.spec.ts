import type { components } from '../../../core/api/generated/api';
import { planRows } from './plan-shapes';

type Row = components['schemas']['PlanRowView'];

const row = (grams: (string | null)[]) =>
  ({
    plate: { run_id: 'run-1', number: '01', name: 'Frame' },
    lines: grams.map((reserved_g) => ({ reserved_g, spool: null, slot: null })),
    times: { starts_at: null, ends_at: null },
    status: 'planned',
    left_out: null,
    waste_missing: false,
    duration_s: null,
  }) as unknown as Row;

describe('planRows', () => {
  it('keeps unknown grams unknown', () => {
    const reserved = planRows([row([]), row(['12.000', null]), row(['12.000', '3.500'])]).map(
      (one) => one.reserveG,
    );

    expect(reserved).toEqual([null, null, '15.500']);
  });
});
