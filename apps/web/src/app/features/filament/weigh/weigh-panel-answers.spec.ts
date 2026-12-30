import { WeighPanelPage, cleanUpWeighing, setUpWeighing } from './weigh-panel-testing';
import { preview, print, spoolRef } from './weigh-testing';
import { amount } from '../text/test-amounts';

const REFRESH_MS = 30_000;

const X = print({ attempt_id: 'print-x', name: 'Label' });
const Y = print({ attempt_id: 'print-y', name: 'Clip' });

const asksWhen = (one = X) => preview({ question: 'print_running', prints: [one] });
const answered = (one = X) => preview({ question: null, prints: [one] });
const measured = (usedG: string, one = X) =>
  preview({ question: 'measured_print', prints: [one], used_g: usedG });

describe('the answers of the weigh panel', () => {
  let page: WeighPanelPage;

  const chosen = () => page.radios.findIndex((radio) => radio.checked);

  beforeEach(async () => {
    setUpWeighing();
    page = await WeighPanelPage.open();
  });

  afterEach(cleanUpWeighing);

  async function refresh(): Promise<void> {
    await page.settle(REFRESH_MS + 300);
  }

  describe('the result while another answer is worked out', () => {
    const left = (netG: string) =>
      preview({ question: null, prints: [X], after: amount({ net_g: netG }) });
    /** Without what only holds room for a result. */
    const text = () => {
      const seen = page.element.cloneNode(true) as HTMLElement;

      seen.querySelectorAll('[aria-hidden="true"]').forEach((hidden) => hidden.remove());

      return seen.textContent!;
    };

    beforeEach(async () => {
      await page.weigh('356', asksWhen());
      await page.choose(1);
      await page.answerPreview(left('141'));
      await page.choose(0);
    });

    it('stays on screen, so that the answers don’t move', async () => {
      expect(text()).toContain('141 g');

      await page.answerPreview(left('137'));

      expect(text()).toContain('137 g');
      expect(text()).not.toContain('141 g');
    });

    it('goes away once the weight on the scale is another one', async () => {
      await page.type('360');

      expect(text()).not.toContain('141 g');
    });

    it('goes away when the server gives no result', async () => {
      page.http.expectOne(({ url }) => url.endsWith('/preview')).error(new ProgressEvent('error'));
      await page.settle();

      expect(text()).not.toContain('141 g');
    });
  });

  describe('to "When did you weigh it?"', () => {
    async function answerFor(one = X, index = 1): Promise<void> {
      await page.weigh('356', asksWhen(one));
      await page.choose(index);
      await page.answerPreview(answered(one));
    }

    it('keeps Before when another device confirms 24 g after the 100 g reading (D4 I461)', async () => {
      await page.answerFacts('200');
      await page.weigh('300', asksWhen());
      await page.choose(0);
      await page.answerPreview(answered());
      await refresh();
      await page.answerPreview(
        preview({ prints: [], reading_net_g: '100', after: amount({ net_g: '76' }) }),
      );
      await page.settle(300);
      page.http.expectNone(({ url }) => url.endsWith('/preview'));
      expect(page.radios).toHaveLength(0);
      expect(page.element.textContent).toContain('76 g');
      await page.press('Save weight');
      expect(page.save().request.body).toMatchObject({
        gross_g: '300',
        when: 'before',
        seen_attempt_id: X.attempt_id,
        weight_only: true,
      });
    });

    it('keeps After it started when the print ends and no longer needs a question', async () => {
      await answerFor();
      await refresh();
      await page.answerPreview(preview({ prints: [] }));
      await page.press('Save weight');
      expect(page.save().request.body).toMatchObject({
        when: 'after_start',
        seen_attempt_id: X.attempt_id,
      });
    });

    it('never applies a hidden Before answer to a replacement reading saved immediately', async () => {
      await answerFor(X, 0);
      await refresh();
      await page.answerPreview(preview({ prints: [] }));
      expect(page.radios).toHaveLength(0);

      // Replacing a selection on a phone need not send an empty input event.
      page.enter('332');
      await page.pressEnter();
      expect(page.save().request.body).toMatchObject({
        gross_g: '332',
        when: null,
        seen_attempt_id: null,
        seen_attempt_ids: [],
      });
    });

    it('keeps the settled timing when only the decimal formatting changes', async () => {
      await answerFor(X, 0);
      await refresh();
      await page.answerPreview(preview({ prints: [] }));
      await page.type('356.000');
      page.enter('356,00');
      await page.pressEnter();
      expect(page.save().request.body).toMatchObject({
        gross_g: '356',
        when: 'before',
        seen_attempt_id: X.attempt_id,
      });
    });

    it.each(['Weigh again', 'clear'])(
      'forgets Before on a fresh reading via %s',
      async (action) => {
        await page.weigh('400', asksWhen());
        await page.choose(0);
        await page.answerPreview(preview({ question: 'heavier', prints: [X] }));
        expect(chosen()).toBe(0);
        if (action === 'clear') {
          await page.type('');
        } else {
          await page.press('Weigh again');
        }
        expect(page.weight.value).toBe('');
        expect(page.radios).toHaveLength(0);
        await page.type('356');
        const request = page.http.expectOne(({ url }) => url.endsWith('/preview'));
        expect(request.request.body).toMatchObject({ when: null, seen_attempt_id: null });
        request.flush(asksWhen());
        await page.settle();
        expect(chosen()).toBe(2);
        await page.press('Save weight');
        expect(page.save().request.body).toMatchObject({
          gross_g: '356',
          when: 'not_sure',
          seen_attempt_id: X.attempt_id,
        });
      },
    );

    it('does not reuse a question when the fresh reading happens to weigh the same', async () => {
      await page.weigh('356', asksWhen(X));
      await page.type('');
      await page.type('356');
      expect(page.radios).toHaveLength(0);
      await page.answerPreview(asksWhen(Y));
      expect(chosen()).toBe(2);
      await page.press('Save weight');
      expect(page.save().request.body).toMatchObject({
        when: 'not_sure',
        seen_attempt_id: Y.attempt_id,
        seen_attempt_ids: [Y.attempt_id],
      });
    });

    it('names its print in a preview too, so that the server asks again for another one', async () => {
      await page.weigh('356', asksWhen());
      await page.choose(1);

      const { request } = page.http.expectOne(({ url }) => url.endsWith('/preview'));

      expect(request.body).toMatchObject({
        when: 'after_start',
        seen_question: null,
        seen_attempt_id: 'print-x',
      });
    });

    it('is asked anew when another print is running by the next refresh', async () => {
      await answerFor();
      await refresh();
      await page.answerPreview(asksWhen(Y));

      expect(page.radios).toHaveLength(3);
      expect(chosen()).toBe(2);

      await page.pressEnter();
      expect(page.save().request.body).toMatchObject({ when: 'not_sure', weight_only: true });
    });

    it('is asked anew when saving finds another print', async () => {
      await answerFor();
      await page.press('Save weight');
      await page.askAnotherQuestion(page.save(), asksWhen(Y));

      expect(chosen()).toBe(2);

      await page.settle(300);
      await page.answerPreview(asksWhen(Y));
      await page.choose(0);
      await page.answerPreview(answered(Y));
      await page.press('Save weight');

      expect(page.save().request.body).toMatchObject({
        when: 'before',
        seen_attempt_id: 'print-y',
      });
    });

    it('is asked anew when "After it ended" is no longer possible', async () => {
      await answerFor(print({ ...X, can_have_ended: true }), 2);
      await refresh();
      await page.answerPreview(asksWhen());

      expect(chosen()).toBe(2);
      await page.pressEnter();
      expect(page.save().request.body).toMatchObject({ when: 'not_sure', weight_only: true });
    });

    it('keeps the default timing for the same reading until the scale is cleared', async () => {
      await page.weigh('356', asksWhen());
      await refresh();
      await page.answerPreview(preview());
      await page.settle(300);
      const again = page.http.expectOne(({ url }) => url.endsWith('/preview'));
      expect(again.request.body).toMatchObject({ when: 'not_sure', seen_attempt_id: X.attempt_id });
      again.flush(preview({ not_counted: 'order_unknown', after: null }));
      await page.settle();
      expect(page.element.textContent).toContain('Timing uncertain');

      await page.type('');
      await page.type('358');
      const fresh = page.http.expectOne(({ url }) => url.endsWith('/preview'));
      expect(fresh.request.body).toMatchObject({ when: null, seen_attempt_id: null });
    });

    it('keeps timing uncertain if the print disappears before Save', async () => {
      await answerFor();
      await refresh();
      const raw = preview({
        not_counted: 'order_unknown',
        after: null,
        delta_g: null,
        reading_net_g: null,
      });
      await page.answerPreview(raw);
      await page.settle(300);
      await page.answerPreview(raw);
      expect(page.radios).toHaveLength(0);
      expect(page.element.textContent).toContain('Timing uncertain');
      await page.press('Save weight');
      expect(page.save().request.body).toMatchObject({
        when: 'not_sure',
        seen_attempt_id: X.attempt_id,
        retain_uncounted: true,
        weight_only: true,
      });
    });

    it('does not turn a correction into counted stock after the print disappears', async () => {
      await answerFor();
      await refresh();
      await page.answerPreview(preview({ not_counted: 'order_unknown', after: null }));
      page.enter('355');
      await page.pressEnter();
      expect(page.save().request.body).toMatchObject({
        gross_g: '355',
        when: 'not_sure',
        seen_attempt_id: X.attempt_id,
        retain_uncounted: true,
      });
    });

    it('is gone when the print ended and the weighing measures it', async () => {
      await answerFor();
      await refresh();
      await page.answerPreview(measured('44'));
      await page.settle(300);
      await page.answerPreview(measured('44'));
      await page.press('Save weight');

      expect(page.save().request.body).toMatchObject({
        when: null,
        use_for_print: false,
        seen_question: 'measured_print',
        seen_attempt_id: 'print-x',
      });
    });

    it('is on screen again, and can be changed, when the form opens again', async () => {
      await answerFor();
      await page.press('Save weight');
      page.save().flush(null, { status: 503, statusText: 'Unavailable' });
      await page.settle();
      page.fixture.destroy();

      page = await WeighPanelPage.open();
      expect(page.weight.value).toBe('356');
      expect(page.weight.readOnly).toBe(true);

      // The look-up never gets through here, so the owner sends it again and it is refused.
      await page.press('Check again');

      const again = page.save();

      expect(again.request.body).toMatchObject({ seen_attempt_id: 'print-x' });
      again.flush(
        { code: 'spool_retired', detail: 'It is used up.', about_key: true },
        { status: 409, statusText: 'Conflict' },
      );
      await page.settle(300);

      page.http
        .match(({ url }) => url.endsWith('/preview'))
        .filter((request) => !request.cancelled)
        .forEach((request) => request.flush(answered()));
      await page.settle();

      expect(chosen()).toBe(1);
      expect(page.radios.every((radio) => !radio.disabled)).toBe(true);
    });
  });

  it('takes two taps and one entry during a print without opening timing', async () => {
    await page.weigh('356', asksWhen());
    expect(page.radios[0].closest('details')?.open).toBe(false);
    expect(page.element.textContent).toContain('Timing uncertain');
    await page.press('Save weight');
    expect(page.save().request.body).toMatchObject({
      weight_only: true,
      when: 'not_sure',
      seen_attempt_id: X.attempt_id,
    });
  });

  it('saves the weight alone in two taps with a measured print (rule 5)', async () => {
    await page.weigh('315', measured('44'));
    expect(page.radios).toHaveLength(0);
    await page.press('Save weight');
    expect(page.save().request.body).toMatchObject({
      weight_only: true,
      use_for_print: false,
      seen_attempt_id: 'print-x',
    });
  });

  it('does not apply an earlier measurement when the typed weight changes', async () => {
    await page.weigh('315', measured('44'));
    page.enter('215');
    await page.pressEnter();
    expect(page.save().request.body).toMatchObject({
      gross_g: '215',
      use_for_print: false,
      seen_question: null,
      seen_attempt_id: null,
    });
  });

  it('binds Do it anyway to the warning and sends a fresh key', async () => {
    await page.weigh('400', preview({ question: 'unconfirmed_prints', prints: [X] }));
    await page.press('Save weight');
    const first = page.save();
    const warning = {
      code: 'heavier',
      kind: 'warning',
      message: 'This leaves 42 g more than before.',
      token: 'only-for-400',
    };
    first.flush(
      { code: 'heavier', detail: warning.message, context: { issues: [warning] }, about_key: true },
      { status: 409, statusText: 'Conflict' },
    );
    await page.settle();
    expect(page.element.textContent).toContain(warning.message);
    await page.press('Do it anyway');
    const second = page.save();
    expect(second.request.body).toMatchObject({
      gross_g: '400',
      override_tokens: ['only-for-400'],
      seen_attempt_ids: ['print-x'],
    });
    expect(second.request.headers.get('Idempotency-Key')).not.toBe(
      first.request.headers.get('Idempotency-Key'),
    );
  });

  it('keeps the weight for another spool, and drops an answer about the first one', async () => {
    await page.weigh('356', asksWhen());
    await page.choose(1);
    await page.pick('spool-c', 'Black C');
    expect(page.element.textContent).toContain('Use 356 g for Black C');
    await page.press('Use 356 g for Black C');
    await page.settle(600);
    expect(page.weight.value).toBe('356');

    await page.answerPreview(preview({ spool: spoolRef({ id: 'spool-c' }) }), 'spool-c');
    await page.press('Save weight');

    expect(page.save('spool-c').request.body).toMatchObject({
      gross_g: '356',
      when: null,
      seen_attempt_id: null,
      seen_attempt_ids: [],
    });
  });
});
