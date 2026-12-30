import { amount } from '../text/test-amounts';
import { savedMessage } from './weigh-messages';
import { planOfSpool, result } from './weigh-testing';

describe('savedMessage', () => {
  it('names what is left', () => {
    expect(savedMessage(result(), '356').text).toBe('Black B: 155 g left');
  });

  it('adds the shortage for the plan', () => {
    const after = amount({ net_g: '138', short_g: '12' });

    expect(savedMessage(result({ after }), '339').text).toBe(
      'Black B: 138 g left, 12 g short for your plan',
    );
  });

  it('offers a new plan when the accepted one is short now', () => {
    const after = amount({ net_g: '138', short_g: '12' });

    expect(savedMessage(result({ after, plan: planOfSpool() }), '339').offersNewPlan).toBe(true);
    expect(savedMessage(result({ after, plan: null }), '339').offersNewPlan).toBe(false);
  });

  it('asks for the empty weight that was left open', () => {
    const saved = savedMessage(result({ not_counted: 'empty_weight_unknown' }), '640');

    expect(saved).toEqual({
      text: 'Black B: 640 g saved · Empty weight unknown. Stock unchanged.',
      asksEmptyWeight: true,
    });
  });

  it('says that a weighing with an unsure order is not counted', () => {
    const after = amount({ net_g: '192', certainty: 'at_most' });

    expect(savedMessage(result({ not_counted: 'order_unknown', after }), '388').text).toBe(
      'Black B: 388 g saved · Timing uncertain. Still at most 192 g.',
    );
  });

  it.each(['640,25 grams', '640.25 g'])('shows one unit after saving %s', (typed) => {
    const raw = result({ not_counted: 'empty_weight_unknown' });
    expect(savedMessage(raw, typed).text).toBe(
      'Black B: 640.25 g saved · Empty weight unknown. Stock unchanged.',
    );
  });

  it('does not invent a weight when the original text is unavailable', () => {
    const raw = result({ not_counted: 'empty_weight_unknown' });
    expect(savedMessage(raw, '').text).toBe(
      'Black B: Reading saved · Empty weight unknown. Stock unchanged.',
    );
  });

  it('says that the print was already confirmed, so the weighing stands alone', () => {
    const savedWith = { attempt_id: 'a', name: 'Front hood', used_g: null, is_complete: true };

    expect(savedMessage(result({ saved_with: savedWith }), '315').text).toBe(
      'Front hood was already confirmed. Black B: 155 g left',
    );
  });
});
