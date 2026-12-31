import { TestRequest } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { SpoolChanges } from '../forms/spool-changes';
import { amount } from '../text/test-amounts';

import { WeighPanelPage, cleanUpWeighing, setUpWeighing } from './weigh-panel-testing';
import { preview, print, result } from './weigh-testing';

describe('WeighPanel', () => {
  let page: WeighPanelPage;

  const refuse = (save: TestRequest, code: string) =>
    save.flush({ code, detail: code, about_key: true }, { status: 409, statusText: 'Conflict' });

  beforeEach(async () => {
    setUpWeighing();
    page = await WeighPanelPage.open();
  });

  afterEach(cleanUpWeighing);

  it('puts Filament left after the same Save buttons on a phone as the weight changes', async () => {
    await page.answerFacts('200');
    const actions = page.element.querySelector('app-submit-summary')!.parentElement!;
    const buttons = [...actions.querySelectorAll('button')];
    expect(buttons).toHaveLength(2);

    for (const weight of ['355', '356']) {
      await page.weigh(weight);
      const result = page.element.querySelector('[role="status"] .t1')!.parentElement!;
      expect(result.textContent).toContain('Filament left');
      expect(result.parentElement).toBe(actions.parentElement);
      expect(result.classList).toContain('max-md:order-last');
      expect([...actions.querySelectorAll('button')]).toEqual(buttons);
      expect(actions.querySelector('button')).toBe(buttons[0]);
    }
  });

  it('sends the answer together with the prints that the page showed', async () => {
    const running = print();

    await page.weigh('356', preview({ question: 'print_running', prints: [running] }));
    await page.choose(1);
    await page.answerPreview(preview({ question: null, prints: [running] }));
    await page.press('Save weight');

    const { request } = page.save();

    expect(request.headers.get('Idempotency-Key')).toBeTruthy();
    expect(request.body).toMatchObject({
      gross_g: '356',
      when: 'after_start',
      seen_question: 'print_running',
      seen_attempt_id: running.attempt_id,
      seen_attempt_ids: [running.attempt_id],
    });
  });

  it('shows the question that came up meanwhile and keeps the weight', async () => {
    await page.weigh('356');
    await page.press('Save weight');
    await page.askAnotherQuestion(
      page.save(),
      preview({ question: 'unconfirmed_prints', prints: [print()] }),
    );

    expect(page.weight.value).toBe('356');
    expect(page.element.textContent).toContain('1 print used this spool');
    expect(page.element.textContent).not.toContain('isn’t saved');

    await page.press('Save weight');

    expect(page.save().request.body).toMatchObject({
      seen_question: 'unconfirmed_prints',
      seen_attempt_ids: ['print-1'],
    });
  });

  it('asks the server again when it says that no print is measured', async () => {
    await page.weigh('356');
    await page.press('Save weight');
    refuse(page.save(), 'print_not_measured');
    await page.settle(600);

    expect(page.weight.value).toBe('356');
    await page.answerPreview(preview());
  });

  it('scene 7 takes three taps and one entry including the blank save', async () => {
    await page.press('Save weight');

    const message = 'Enter the weight on the scale.';
    expect(page.weight.closest('.field')?.textContent).toContain(message);
    expect(page.element.querySelector('app-submit-summary')?.textContent).toContain(message);
    expect(document.activeElement).toBe(page.weight);
    expect(page.weight.getAttribute('aria-invalid')).toBe('true');
    expect(page.saves()).toHaveLength(0);

    await page.answerFacts('200');
    const stock = (grams: string) =>
      amount({ net_g: grams, free_g: grams, new_plates_g: grams, expected_left_g: grams });
    const reading = {
      before: stock('403'),
      after: stock('400'),
      reading_net_g: '400',
      plan: null,
    };
    await page.weigh('600', preview({ ...reading, holds: [] }));
    expect(page.element.textContent).toContain('Empty spool · 200 g');
    expect(page.element.querySelector('[role="status"] .t1')?.textContent).toContain('400 g');
    await page.press('Save weight');
    const save = page.save();
    expect(save.request.body).toMatchObject({
      gross_g: '600',
      tare_g: null,
      weight_only: true,
      retain_uncounted: true,
      use_for_print: false,
    });
    expect(page.weight.hasAttribute('aria-invalid')).toBe(false);
    save.flush(result(reading));
    await page.settle();
    expect(page.finished).toBe(1);
    expect(page.saves()).toHaveLength(0);
    page.http.expectNone(({ method, url }) => method === 'POST' && url.endsWith('/apply'));
  });

  it('reports the stored weighing and is done', async () => {
    const saved: unknown[] = [];

    page.fixture.componentInstance.saved.subscribe((value) => saved.push(value));

    await page.weigh('356');
    await page.press('Save weight');
    page.save().flush(result());
    await page.settle();

    expect(saved).toHaveLength(1);
    expect(page.finished).toBe(1);
  });

  it('reads the spool again after a change that arrived while its own save was on the way', async () => {
    const spoolReads = () => page.http.match('/api/v1/spools/spool-b');

    await page.answerFacts(null);
    await page.weigh('356');
    await page.press('Save weight');

    const save = page.save();

    TestBed.inject(SpoolChanges).changed();
    await page.settle();

    expect(spoolReads()).toHaveLength(0);

    refuse(save, 'invalid_input');
    await page.settle();

    expect(spoolReads()).toHaveLength(1);
  });
});
