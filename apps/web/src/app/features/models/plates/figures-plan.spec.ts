import { type FiguresEffect, planLines } from './figures-plan';

function effect(more: string | null, room: string | null, waste = false): FiguresEffect {
  return {
    plate: { name: 'Plate 05', number: '05' } as FiguresEffect['plate'],
    can_be_planned: true,
    still_fits: null,
    waste_missing: waste,
    lines: [
      {
        planned_run_id: 'r1',
        channel: 1,
        spool_id: 's1',
        spool_label: 'Black A',
        spool_code: null,
        reserved_g: '147',
        needed_g: more === null ? null : '149',
        more_g: more,
        room_g: room,
      },
    ],
  };
}

describe('the lines of "Your plan"', () => {
  it('names the difference and whether the spool has room', () => {
    expect(planLines([effect('2', '176')])[0].text).toContain('Black A still has room');
    expect(planLines([effect('2', '1')])[0].text).toContain('has no room');
    expect(planLines([effect('2', null)])[0].text).toContain('isn’t known whether');
  });

  it('never says "still enough" for unknown grams or without waste', () => {
    expect(planLines([effect(null, '176')])[0].text).not.toContain('still enough');
    expect(planLines([effect('0', '176', true)])[0].text).toContain('without colour-change waste');
    expect(planLines([effect('0', '176')])[0].text).toContain('still enough');
  });

  it('adds up what several prints take from one spool', () => {
    const one = effect('2', '3');
    const two = {
      ...one,
      still_fits: false,
      lines: [one.lines[0], { ...one.lines[0], planned_run_id: 'r2' }],
    };
    const words = planLines([two])
      .map((line) => line.text)
      .join(' ');

    expect(words).not.toContain('still has room');
    expect(words).toContain('Black A has no room for the 4.00 g more they need together');
    expect(planLines([{ ...two, lines: [two.lines[0]] }])[0].text).toContain('still has room');
  });

  it('says that figures which are not current are not used for a new plan', () => {
    const old = { ...effect('0', '1'), can_be_planned: false, lines: [] };

    expect(planLines([old])[0].text).toContain('can’t be used for a new plan yet');
  });
});
