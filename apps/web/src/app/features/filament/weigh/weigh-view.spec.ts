import { amount } from '../text/test-amounts';
import { hold, preview, print } from './weigh-testing';
import { WeighState, weighView } from './weigh-view';

function state(changes: Partial<WeighState> = {}): WeighState {
  return {
    preview: preview(),
    asked: null,
    running: null,
    measured: null,
    when: null,
    useForPrint: true,
    printId: null,
    words: null,
    slot: 1,
    ...changes,
  };
}

const labels = (input: WeighState) => weighView(input).buttons.map((button) => button.label);

describe('weighView, one row of D4 each', () => {
  it('refuses a weight below the empty spool and offers to change it or pick another', () => {
    const below = preview({ question: 'below_empty', after: null, below_empty_by_g: '21' });
    const view = weighView(state({ preview: below }));

    expect(view.fieldProblem?.title).toBe('That’s 21 g less than the empty spool.');
    expect(view.result).toBeNull();
    expect(labels(state({ preview: below }))).toEqual([
      'Save weight',
      'Change the empty weight',
      'Pick another spool',
    ]);
  });

  it('waits for an answer about a print that is using the spool', () => {
    const running = print();
    const asked = preview({ question: 'print_running', prints: [running] });
    const view = weighView(state({ preview: asked, asked, running }));

    expect(view.context).toBe('In slot 1, printing since 18:01');
    expect(view.choices?.options.map((option) => option.value)).toEqual([
      'before',
      'after_start',
      'not_sure',
    ]);
    expect(view.result).toBeNull();
    // The room of the result, so that it pushes no answer away when it comes.
    expect(view.room).not.toBeNull();
    expect(view.buttons).toEqual([
      { action: 'save', label: 'Save weight', primary: true, unavailable: 'Choose one first' },
    ]);
  });

  it('offers "After it ended" only when the print can have ended', () => {
    const running = print({ can_have_ended: true });
    const asked = preview({ question: 'print_running', prints: [running] });
    const view = weighView(state({ preview: asked, running }));

    expect(view.choices?.options.map((option) => option.value)).toContain('after_end');
    expect(view.choices?.notes[0].title).toBe('Filamentry doesn’t know if the print has ended');
  });

  it('says no more that the print may have ended once "After it ended" is chosen', () => {
    const running = print({ can_have_ended: true });
    const asked = preview({ question: 'print_running', prints: [running] });
    const view = weighView(state({ preview: asked, asked, running, when: 'after_end' }));

    expect(view.choices?.options).toHaveLength(4);
    expect(view.choices?.notes).toEqual([]);
  });

  it('shows the result and "Save and weigh next" after that answer', () => {
    const running = print({ has_estimate: true });
    const after = amount({
      certainty: 'at_most',
      net_g: '176',
      reserved_g: '174',
      free_g: null,
      free_unknown_until: 'print_ends',
    });
    const holds = [hold({ print_id: running.attempt_id, grams: '27', label: 'Lower panel' })];
    const answered = preview({ question: null, prints: [running], after, holds });
    const view = weighView(state({ preview: answered, running, when: 'after_start' }));

    expect(view.result?.left).toBe('At most 176 g');
    expect(view.result?.facts).toEqual([
      { label: 'Reserved', value: '174 g, 27 g of it for this print' },
      { label: 'Free to use', value: 'Unknown until the print ends' },
    ]);
    expect(view.result?.note).toBeNull();
    expect(labels(state({ preview: answered, running, when: 'after_start' }))).toEqual([
      'Save weight',
      'Save and weigh next',
    ]);
  });

  it('asks whether the print used the difference, with "Yes" chosen beforehand', () => {
    const measured = print({ name: 'Front hood and grille' });
    const asked = preview({
      question: 'measured_print',
      prints: [measured],
      used_g: '44',
      after: amount({ net_g: '114' }),
      delta_g: '-44',
    });
    const view = weighView(state({ preview: asked, measured }));

    expect(view.choices?.intro?.title).toBe('This looks like 44 g used by Front hood and grille');
    expect(view.result?.detail).toBe('Measured now, 44 g less than before');
    expect(labels(state({ preview: asked, measured }))).toEqual(['Save weight and use', 'Cancel']);
  });

  it('names the prints that are not confirmed', () => {
    const prints = [print({ name: 'Two-tone label' }), print({ name: 'Short gauge' })];
    const asked = preview({ question: 'unconfirmed_prints', prints, delta_g: '-58' });
    const view = weighView(state({ preview: asked }));

    expect(view.message?.text).toContain('2 prints used this spool');
    expect(view.message?.text).toContain('Two-tone label and Short gauge');
    expect(labels(state({ preview: asked }))).toEqual(['Save weight', 'Cancel']);
  });

  it('keeps a difference apart from a print when the amount before was rough', () => {
    const asked = preview({
      question: 'unconfirmed_prints',
      prints: [print({ name: 'Desk hook' })],
      before: amount({ certainty: 'rough', net_g: '500' }),
      after: amount({ net_g: '300' }),
      delta_g: '-200',
    });

    expect(weighView(state({ preview: asked })).message?.text).toBe(
      '500 g was a rough amount, so the 200 g isn’t saved as filament of Desk hook. ' +
        'It only corrects the spool. Desk hook stays in “Prints to confirm”.',
    );
  });

  it('asks first when the spool got heavier', () => {
    const asked = preview({
      question: 'heavier',
      after: amount({ net_g: '358' }),
      delta_g: '200',
    });

    expect(weighView(state({ preview: asked })).message?.title).toBe(
      '358 g left, 200 g more than before',
    );
    expect(labels(state({ preview: asked }))).toEqual([
      'Weigh again',
      'Pick another spool',
      'It’s right, save 358 g',
    ]);
  });

  it('notes a plan that falls short, and still saves', () => {
    const after = amount({ net_g: '138', short_g: '12' });
    const asked = preview({ question: 'short', after });
    const view = weighView(state({ preview: asked }));

    expect(view.message).toEqual({
      title: '138 g left, 12 g short for your plan',
      text: 'Plate 06, Front hood and grille, needs 150 g on this spool.',
    });
    expect(labels(state({ preview: asked }))).toEqual(['Save weight', 'Cancel']);
  });

  it('otherwise shows the figures and both save buttons', () => {
    const view = weighView(state());

    expect(view.result?.facts).toEqual([
      { label: 'Before', value: '158 g' },
      { label: 'Difference', value: '3 g less' },
      { label: 'Reserved', value: '150 g for plate 06, Front hood and grille' },
      { label: 'Free to use', value: '5 g' },
    ]);
    expect(view.result?.note?.text).toBe('Your plan still works with this weight.');
    expect(view.summary).toBe('155 g left, 3 g less than before. Your plan still works.');
    expect(labels(state())).toEqual(['Save weight', 'Save and weigh next']);
  });

  it('leaves the difference out when the amount before was unknown', () => {
    const unknown = preview({
      before: amount({ certainty: 'unknown', net_g: null }),
      delta_g: null,
    });

    expect(weighView(state({ preview: unknown })).result?.facts[0]).toEqual({
      label: 'Before',
      value: 'Unknown',
    });
    expect(
      weighView(state({ preview: unknown })).result?.facts.map((fact) => fact.label),
    ).not.toContain('Difference');
  });

  it('keeps the radios while the answer is being worked out', () => {
    const running = print();
    const view = weighView(
      state({ preview: null, asked: preview({ prints: [running] }), running, when: 'after_start' }),
    );

    expect(view.choices?.kind).toBe('when');
  });

  it('keeps only the number while there is no answer from the server', () => {
    const view = weighView(state({ preview: null }));

    expect(view.result).toBeNull();
    expect(labels(state({ preview: null }))).toEqual(['Save weight', 'Save and weigh next']);
  });
});

describe('weighView, opened from the form of a print', () => {
  it('uses the words for it, without a next spool', () => {
    expect(labels(state({ printId: 'print-1' }))).toEqual(['Use this weight', 'Cancel']);
    expect(
      labels(state({ printId: 'print-1', words: { save: 'Use it', cancel: 'Back' } })),
    ).toEqual(['Use it', 'Back']);
  });

  it('says what it measured of the print', () => {
    const measured = preview({
      measures: { used_g: '44', reason: null },
      holds: [hold({ print_id: 'print-1', label: 'Front hood and grille' })],
    });
    const view = weighView(state({ preview: measured, printId: 'print-1' }));

    expect(view.result?.measures[0]).toBe('This looks like 44 g used by Front hood and grille');
  });
});
