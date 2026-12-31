import { HttpTestingController } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { Surfaces } from '../../../shared/ui/surface';
import { cleanUpPage, find, settle } from '../../../shared/ui/surface/surface-testing';
import {
  answer,
  button,
  dialogText,
  loseAnswer,
  press,
  setUpOrganise,
  type,
} from '../../library/select/organise-testing';
import { spoolData } from '../spool/test-spool';
import { amount } from '../text/test-amounts';
import { openCorrectAmountDialog } from './correct-amount-dialog';

const PAGE = '/api/v1/filament/spools/black-a';

const WEIGH = `${PAGE}/weigh-ins`;

const PREVIEW = `${WEIGH}/preview`;

function printing(attemptId: string, name: string) {
  return {
    question: 'print_running',
    before: amount(),
    after: null,
    prints: [{ attempt_id: attemptId, name, can_have_ended: false }],
  };
}

describe('"Correct the amount"', () => {
  let http: HttpTestingController;

  const grams = () => type('app-spool-grams-field input', '180');

  /** A newer choice cancels the preview before it, so only the newest one is answered. */
  async function answerPreview(body: object): Promise<void> {
    await settle();

    const request = http.match((one) => one.url === PREVIEW).at(-1)!;

    if (!request.cancelled) {
      request.flush(body);
    }

    await settle();
  }

  async function choose(text: string): Promise<void> {
    const label = [...document.querySelectorAll('label')].find((one) =>
      one.textContent?.includes(text),
    )!;

    label.querySelector('input')!.click();
    await settle();
  }

  async function open(): Promise<void> {
    openCorrectAmountDialog(TestBed.inject(Surfaces), { spoolId: 'black-a', mode: 'correct' });
    await answer(http, PAGE, spoolData().page);
  }

  beforeEach(async () => {
    sessionStorage.clear();
    http = await setUpOrganise();
    await open();
    await choose('The number was wrong');
    await grams();
    await answerPreview(printing('print-a', 'Desk hook'));
  });

  afterEach(cleanUpPage);

  it('never sends a third decimal as a thousandfold stock adjustment', async () => {
    await choose('I threw some away');
    await type('app-spool-grams-field input', '1.234');
    await press('Set the amount');
    expect(find('app-submit-summary').textContent).toContain('Use at most two decimals.');
    http.expectNone('/api/v1/spools/black-a/adjustments');
  });

  it('saves without a timing tap and keeps the amount uncounted (rule 5)', async () => {
    await press('Save, not counted');
    expect(http.expectOne(WEIGH).request.body).toMatchObject({
      when: 'not_sure',
      seen_attempt_id: 'print-a',
    });
  });

  it('explains a disposal larger than the stock without writing', async () => {
    await choose('I threw some away');
    await type('app-spool-grams-field input', '350');
    await press('Take off 350 g');
    expect(find('app-submit-summary').textContent).toContain('Enter less, or weigh it.');
    http.expectNone('/api/v1/spools/black-a/adjustments');
  });

  it('asks again, about the print that is running now, when a form is opened again', async () => {
    await choose('Before the print started');
    await answerPreview({ ...printing('print-a', 'Desk hook'), question: null });
    await press('Set to 180 g');
    await loseAnswer(http, WEIGH);
    await press('Close');

    await open();
    const preview = http.match((one) => one.url === PREVIEW).at(-1)!;

    // Without an answer in it, so that the server asks and the question can be seen.
    expect(preview.request.body).toMatchObject({ when: null });
  });

  it('forgets the answer when the kind stops asking', async () => {
    await choose('not sure');
    await answerPreview(printing('print-a', 'Desk hook'));

    await choose('I threw some away');

    expect(button('Take off 180 g')).toBeTruthy();
  });

  it('saves a disposal without a question', async () => {
    await choose('I threw some away');
    await press('Take off 180 g');

    const request = http.expectOne('/api/v1/spools/black-a/adjustments');

    expect(request.request.body).toEqual({ kind: 'disposal', grams: '180.00', reason: '' });
  });

  it('asks again when another print started, and takes the new answer', async () => {
    await choose('Before the print started');
    await answerPreview({ ...printing('print-a', 'Desk hook'), question: null });
    await press('Set to 180 g');

    await answer(
      http,
      WEIGH,
      {
        code: 'question_changed',
        detail: 'There is another question first.',
        status: 409,
        about_key: true,
        context: { preview: printing('print-b', 'Cable clip') },
      },
      409,
    );

    // The preview is about the new print, and the old answer is gone.
    const preview = http.match((one) => one.url === PREVIEW).at(-1)!;

    expect(preview.request.body).toMatchObject({ seen_attempt_id: 'print-b', when: null });
    preview.flush(printing('print-b', 'Cable clip'));
    await settle();
    expect(dialogText()).toContain('Cable clip is printing from it');

    await choose('After it started');
    await answerPreview({ ...printing('print-b', 'Cable clip'), question: null });
    await press('Set to 180 g');

    const saved = http.expectOne(WEIGH);

    expect(saved.request.body).toMatchObject({
      seen_attempt_id: 'print-b',
      when: 'after_start',
    });
  });
});

describe('focus after a spool loads', () => {
  afterEach(cleanUpPage);

  it.each(['correct', 'rough'] as const)(
    'moves from the %s heading to the first field',
    async (mode) => {
      const http = await setUpOrganise();
      openCorrectAmountDialog(TestBed.inject(Surfaces), { spoolId: 'black-a', mode });
      await settle();

      expect(document.activeElement).toBe(find('[data-surface-title]'));
      await answer(http, PAGE, spoolData().page);

      const field = mode === 'correct' ? 'app-radio-field input' : 'app-spool-grams-field input';
      expect(document.activeElement).toBe(find(field));
    },
  );
});
