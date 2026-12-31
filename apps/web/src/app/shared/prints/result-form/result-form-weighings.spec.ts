/** The question about a weighing for spools and times that aren't those the server knows. */
import type { AttemptView, ResultFormFacts, WeighingQuestion } from './api-types';
import {
  AFTER_TYPING_MS,
  DRAFT_FORM,
  answerPreviews,
  attempt,
  blackC,
  button,
  chooseSpool,
  confirm,
  effect,
  element,
  facts,
  gramsField,
  http,
  open,
  press,
  previews,
  refusal,
  saves,
  setUpResultForm,
  settle,
  type,
  typeIn,
} from './result-form-testing';
import requests from './weighing-requests.json';

setUpResultForm();

const [line] = facts().lines;

const AT_18_12 = '2026-01-15T17:12:00Z';

const AT_18_50 = '2026-01-15T17:50:00Z';

const unknownLine = { ...line, spool: null, suggested_g: null, estimate_g: null };

function question(weighed_at: string, effective_weighed_at = weighed_at): WeighingQuestion {
  return {
    weighed_at,
    effective_weighed_at,
    net_g: '172',
    seen_running: false,
    first_part_g: '20',
  };
}

function weighedDuring(spoolId: string, weighedAt: string, effectiveAt = weighedAt) {
  return {
    code: 'weigh_in_during_print',
    detail: 'It was weighed while this print may have been running.',
    context: {
      spool_id: spoolId,
      weighed_at: weighedAt.replace('Z', '+00:00'),
      effective_weighed_at: effectiveAt.replace('Z', '+00:00'),
    },
    about_key: true,
  };
}

/** The server as it is: it refuses grams of a weighed spool until the line says what came after. */
async function answerAsLedger(
  weighed: Record<string, string>,
  effective: Record<string, string> = weighed,
): Promise<void> {
  for (let round = 0; round < 6; round += 1) {
    for (const request of previews()) {
      const unanswered = request.request.body.lines.find(
        (one: { spool_id: string; after_weigh_in_g: string | null; part_after_unknown: boolean }) =>
          weighed[one.spool_id] && one.after_weigh_in_g === null && !one.part_after_unknown,
      );

      if (unanswered) {
        const { spool_id: id } = unanswered;

        request.flush(weighedDuring(id, weighed[id], effective[id]), refusal);
      } else {
        request.flush({ spools: [], is_saved_as: 'done', held_unknown_spool: false });
      }
    }

    await settle(AFTER_TYPING_MS);
  }
}

function radios(): HTMLInputElement[] {
  return [...element.querySelectorAll<HTMLInputElement>('app-filament-line input[type=radio]')];
}

const log = { use: 'log', about: { name: 'Desk hook' } } as const;

it('asks about the weighing of a spool that is chosen in the log', async () => {
  await open(log, facts({ said: 'by_hand', lines: [unknownLine] }));
  await chooseSpool(button('Choose'), blackC);
  await settle(AFTER_TYPING_MS);
  http.expectNone('/api/v1/printer/attempts');

  const [asked] = http.match(DRAFT_FORM);

  expect(asked.request.body.lines).toMatchObject([{ spool_id: 'black-c', grams: null }]);
  asked.flush(facts({ lines: [{ ...line, spool: blackC, question: question(AT_18_12) }] }));
  await settle();

  expect(element.textContent).toContain('You weighed Black C at 18:12.');
  expect(element.textContent).toContain('Was the print done when you weighed it?');
  http.expectNone('/api/v1/printer/attempts');

  radios()[1].click();
  await settle();
  await type('10');
  previews('/api/v1/printer/attempts/preview').forEach((request) =>
    request.flush({ spools: [], is_saved_as: 'done', held_unknown_spool: false }),
  );
  await settle();
  await press('Primary action');

  const save = http.expectOne('/api/v1/printer/attempts');

  expect(save.request.body.lines).toMatchObject([
    { spool_id: 'black-c', grams: '30', after_weigh_in_g: '10.00' },
  ]);
});

const LOG = '/api/v1/printer/attempts';

/** Types 30 g on a spool that was weighed, and saves: the question comes only then. */
async function askedAfterTyping(): Promise<void> {
  await open(log, facts({ said: 'by_hand', lines: [unknownLine] }));
  await chooseSpool(button('Choose'), blackC);
  await type('30');
  await press('Primary action');
  http.match(DRAFT_FORM).forEach((request) =>
    request.flush(
      facts({
        lines: [
          { ...line, spool: blackC, question: { ...question(AT_18_12), first_part_g: null } },
        ],
      }),
    ),
  );
  await settle();

  expect(element.textContent).toContain('Was the print done when you weighed it?');
  http.expectNone(LOG);
}

async function saveLog(): Promise<void> {
  await settle(AFTER_TYPING_MS);
  await press('Primary action');
  previews(`${LOG}/preview`).forEach((request) =>
    request.flush({ spools: [], is_saved_as: 'done', held_unknown_spool: false }),
  );
  await settle();
}

it.each([
  { answer: 'Yes', at: 0, sent: { grams: '30', after_weigh_in_g: '0' } },
  { answer: 'I don’t know', at: 2, sent: { grams: '30', part_after_unknown: true } },
])('keeps typed grams when the question that follows gets "$answer"', async ({ at, sent }) => {
  await askedAfterTyping();
  radios()[at].click();
  await settle();

  expect(gramsField().value).toBe('30');

  await saveLog();
  const [saved] = http.expectOne(LOG).request.body.lines;

  expect(Number(saved.grams)).toBe(Number(sent.grams));
  expect(saved).toMatchObject({ ...sent, grams: saved.grams });
});

it('asks again after "No", and never saves without the grams that were typed', async () => {
  await askedAfterTyping();
  radios()[1].click();
  await settle();

  // The field asks for the part after the weighing now, so the 30 g can't be the answer.
  expect(gramsField().value).toBe('');
  expect(element.textContent).toContain('You entered 30 g for the whole print.');

  await press('Primary action');
  http.expectNone(LOG);

  await type('12');
  await saveLog();
  const [saved] = http.expectOne(LOG).request.body.lines;

  // 30 December: "changing an answer keeps the grams".
  expect(Number(saved.grams)).toBe(30);
  expect(Number(saved.after_weigh_in_g)).toBe(12);
});

it('brings typed grams back when the owner returns to "Yes"', async () => {
  await askedAfterTyping();

  for (const [at, value] of [
    [1, ''],
    [0, '30'],
    [2, '30'],
  ] as const) {
    radios()[at].click();
    await settle();

    expect(gramsField().value).toBe(value);
  }
});

it('never empties typed grams in silence, whichever answer came first', async () => {
  await askedAfterTyping();
  radios()[0].click();
  await settle();
  radios()[1].click();
  await settle();

  expect(gramsField().value).toBe('');
  expect(element.textContent).toContain('You entered 30 g for the whole print.');

  await press('Primary action');
  http.expectNone(LOG);
  expect(element.textContent).toContain('Fill in the grams');

  radios()[2].click();
  await settle();

  expect(gramsField().value).toBe('30');
});

it('keeps grams that were typed before the question was answered', async () => {
  await askedAfterTyping();
  await type('5');
  radios()[1].click();
  await settle();

  expect(gramsField().value).toBe('');
  expect(element.textContent).toContain('You entered 5 g for the whole print.');

  radios()[0].click();
  await settle();

  expect(gramsField().value).toBe('5');
});

it('fills in what the weighing measured when "No, 6 g" becomes "Yes"', async () => {
  await open(
    confirm,
    facts({
      end: endUnseen,
      lines: [{ ...line, suggested_g: null, question: question(AT_18_12) }],
    }),
  );
  radios()[1].click();
  await settle();
  await type('6');
  radios()[0].click();
  await settle();

  expect(Number(gramsField().value)).toBe(20);
  expect(element.textContent).not.toContain('You entered 6 g');
});

it('asks about every chosen or added spool before it is confirmed', async () => {
  await open(confirm, facts({ lines: [{ ...unknownLine, channel: 1 }] }));
  await chooseSpool(button('Choose'), blackC);
  await answerAsLedger({ 'black-c': AT_18_12 });

  // The print was seen running then, so only what came after it is asked.
  expect(element.textContent).toContain('while this print was running');
  expect(gramsField().placeholder).toBe('Unknown');
  expect(saves()).toEqual([]);

  await type('10');
  await answerAsLedger({ 'black-c': AT_18_12 });
  await press('Primary action');

  expect(saves()[0].request.body.lines).toMatchObject([
    { spool_id: 'black-c', grams: null, after_weigh_in_g: '10.00' },
  ]);
});

it('asks about an added spool too', async () => {
  await open(confirm);
  await chooseSpool(button('Add another spool'), blackC);
  await typeIn(gramsField(1), '30');
  await answerAsLedger({ 'black-c': AT_18_12 });

  expect(radios()).toHaveLength(2);
  expect(element.textContent).toContain('You entered 30 g for the whole print.');
});

it('asks what the save refuses when asking before didn’t work', async () => {
  await open(confirm, facts({ lines: [unknownLine], end: endUnseen }));
  await chooseSpool(button('Choose'), blackC);
  await type('30');
  previews().forEach((request) => request.flush(null, { status: 500, statusText: 'Broken' }));
  await settle();
  await press('Primary action');

  saves()[0].flush(weighedDuring('black-c', AT_18_12), refusal);
  await settle();

  expect(radios()).toHaveLength(3);
  expect(element.textContent).toContain('You entered 30 g for the whole print.');
});

const endUnseen = { ended_by: '2026-01-15T18:30:00Z', earliest_at: null, is_seen: false };

const byHand: AttemptView = {
  ...attempt,
  origin: 'manual',
  started_at: '2026-01-15T17:00:00Z',
  owner_result: 'good',
  usage_confirmed: true,
  settlement_number: 4,
};

/** Logged until 18:30, weighed at 18:12, and saved with "No" and 6 g. */
const loggedWithAnswer: ResultFormFacts = facts({
  said: 'by_hand',
  end: { ended_by: '2026-01-15T17:30:00Z', earliest_at: '2026-01-15T17:30:00Z', is_seen: true },
  lines: [{ ...line, suggested_g: null, estimate_g: null, question: question(AT_18_12) }],
  saved: {
    result: 'good',
    parts: [],
    lines: [
      {
        spool_id: 'black-a',
        channel: 1,
        grams: '26',
        provenance: 'manual',
        after_weigh_in_g: '6',
        part_after_unknown: false,
      },
    ],
    saved_at: '2026-01-15T19:00:00Z',
    before_the_end: false,
  },
});

async function endAt(time: string): Promise<void> {
  const field = element.querySelectorAll<HTMLInputElement>('app-times-fields input')[3];

  await typeIn(field, time);
  field.dispatchEvent(new Event('blur'));
  await settle(AFTER_TYPING_MS);
}

it.each([
  ['2026-01-15T10:45:00Z', '11:45'],
  ['2026-01-16T14:10:00Z', '15:10'],
])(
  'uses the ledger weighing time when logging with no start (real time %s)',
  async (real, shown) => {
    await open(log, facts({ said: 'by_hand', lines: [unknownLine] }));
    const endDay = element.querySelectorAll<HTMLInputElement>('app-times-fields input')[2];

    await typeIn(endDay, '2026-01-15');
    await endAt('20:00');
    await chooseSpool(button('Choose'), blackC);
    await settle(AFTER_TYPING_MS);
    const drafts = http.match(DRAFT_FORM).filter((request) => !request.cancelled);

    expect(drafts).not.toHaveLength(0);
    drafts.forEach((request) =>
      request.flush(
        facts({
          said: 'by_hand',
          lines: [{ ...line, spool: blackC, question: question(real, '2026-01-15T10:45:00Z') }],
        }),
      ),
    );
    await settle();

    expect(element.textContent).toContain(`You weighed ${blackC.label} at ${shown}.`);
    expect(radios().map((radio) => radio.checked)).toEqual([false, true, false]);
    expect(radios()[0].disabled).toBe(true);
    expect(gramsField().value).toBe('');
    expect(gramsField().placeholder).toBe('Unknown');
    http.expectNone(LOG);
    await type('5');
    await saveLog();
    expect(http.expectOne(LOG).request.body).toMatchObject({
      started_at: null,
      ended_at: '2026-01-15T19:00:00.000Z',
      lines: [{ grams: '25', after_weigh_in_g: '5.00' }],
    });
  },
);

it('uses a reported end to choose No even if a saved answer said Yes', async () => {
  const saved = loggedWithAnswer.saved!;
  await open(
    { use: 'change', printId: 'print' },
    {
      ...loggedWithAnswer,
      said: 'finished',
      saved: { ...saved, lines: [{ ...saved.lines[0], after_weigh_in_g: '0' }] },
    },
    { ...byHand, origin: 'observed', started_at: null },
  );

  expect(radios().map((radio) => radio.checked)).toEqual([false, true, false]);
  expect(gramsField().value).toBe('');
  expect(element.textContent).toContain('You entered 26 g for the whole print.');
});

it.each([
  [AT_18_50, '18:50'],
  ['2026-01-15T19:50:00Z', '20:50'],
])(
  'asks again when the new end is after the ledger weighing (real time %s)',
  async (real, shown) => {
    await open({ use: 'change', printId: 'print' }, loggedWithAnswer, byHand);
    expect(gramsField().value).toBe('6');

    await endAt('19:00');
    await answerAsLedger({ 'black-a': real }, { 'black-a': AT_18_50 });

    expect(element.textContent).toContain(`You weighed Black A at ${shown}.`);
    expect(radios().map((radio) => radio.checked)).toEqual([false, true, false]);
    expect(gramsField().value).toBe('');
    expect(element.textContent).toContain('You entered 6 g for after an earlier weighing.');

    await press('Save change');
    expect(saves()).toEqual([]);
  },
);

it('keeps the answer when the same weighing is still inside the print', async () => {
  await open({ use: 'change', printId: 'print' }, loggedWithAnswer, byHand);
  await endAt('18:35');
  await answerAsLedger({ 'black-a': AT_18_12 });

  expect(gramsField().value).toBe('6');

  await press('Save change');
  await answerPreviews();

  expect(saves()[0].request.body.lines).toMatchObject([{ grams: '26', after_weigh_in_g: '6.00' }]);
});

it('keeps the whole 12.7 g through Change, No, Save change in three taps', async () => {
  const saved = loggedWithAnswer.saved!;
  await open(
    { use: 'change', printId: 'print' },
    {
      ...loggedWithAnswer,
      end: { ...loggedWithAnswer.end, earliest_at: null, is_seen: false },
      saved: {
        ...saved,
        lines: [
          { ...saved.lines[0], grams: '12.7', after_weigh_in_g: null, part_after_unknown: true },
        ],
      },
    },
    { ...byHand, started_at: null, ended_after: null },
  );
  radios()[1].click();
  await settle();
  expect(gramsField().value).toBe('');
  await answerPreviews();
  await press('Save change');
  await answerPreviews();
  const [change] = saves();
  expect(Number(change.request.body.lines[0].grams)).toBe(12.7);
  expect(change.request.body.lines[0].part_after_unknown).toBe(true);
});

it('Log + Save as good counts the suggested amount after weighing in two taps', async () => {
  const marked = { ...question(AT_18_12), counted_after: true };
  await open(log, facts({ said: 'by_hand', lines: [{ ...line, question: marked }] }));
  expect(element.textContent).toContain('Counted after your weighing of 18:12');
  expect(radios()).toHaveLength(0);
  await press('Save as good');
  previews(LOG + '/preview').forEach((r) =>
    r.flush({ spools: [], is_saved_as: 'done', held_unknown_spool: false }),
  );
  await settle();
  // Final phone rule, “not answered: the field is absent from the request”.
  expect(http.expectOne(LOG).request.body.lines[0]).toStrictEqual({
    spool_id: 'black-a',
    channel: 1,
    grams: '4.00',
    provenance: 'slicer',
  });
});

it('offers recent models on the first tap in the empty search', async () => {
  await open({ use: 'log' });
  element.querySelector<HTMLInputElement>('[data-printed-name]')!.focus();
  await settle();
  http
    .expectOne((r) => r.url === '/api/v1/catalogue/models' && !r.params.get('text'))
    .flush({ items: [{ id: 'one', name: 'Sleeve' }] });
  await settle();
  expect(button('Sleeve')).toBeTruthy();
});

it('restores the typed part after No, Yes, No in three taps', async () => {
  await open(
    confirm,
    facts({
      end: endUnseen,
      lines: [{ ...line, suggested_g: null, question: question(AT_18_12) }],
    }),
  );
  radios()[1].click();
  await settle();
  await type('6');
  radios()[0].click();
  await settle();
  expect(Number(gramsField().value)).toBe(20);
  radios()[1].click();
  await settle();
  expect(gramsField().value).toBe('6');
});

it('Change, enter 13 g and Save change keep an earlier zero after weighing in two taps', async () => {
  const saved = loggedWithAnswer.saved!;
  await open(
    { use: 'change', printId: 'print' },
    {
      ...loggedWithAnswer,
      end: endUnseen,
      lines: [{ ...line, question: { ...question(AT_18_12), counted_after: true } }],
      saved: { ...saved, lines: [{ ...saved.lines[0], grams: '12', after_weigh_in_g: '0' }] },
    },
    { ...byHand, started_at: null, ended_after: null },
  );
  await type('13');
  await answerPreviews();
  await press('Save change');
  await answerPreviews();
  const [change] = saves();
  expect(change.request.body.lines[0]).toMatchObject({
    grams: '13.00',
    after_weigh_in_g: '0',
    part_after_unknown: false,
  });
});

it('allows a typed whole total when an entered end time selects No in two taps', async () => {
  await open(
    { use: 'change', printId: 'print' },
    {
      ...loggedWithAnswer,
      lines: [{ ...line, question: null }],
      saved: {
        ...loggedWithAnswer.saved!,
        lines: [{ ...loggedWithAnswer.saved!.lines[0], after_weigh_in_g: null }],
      },
    },
    byHand,
  );
  await type('13');
  await endAt('19:00');
  await answerAsLedger({ 'black-a': AT_18_50 });
  expect(radios()[1].checked).toBe(true);
  await press('Save change');
  await answerAsLedger({ 'black-a': AT_18_50 });
  const [change] = saves();
  expect(change.request.body.lines[0]).toMatchObject({
    grams: '13.00',
    part_after_unknown: true,
    after_weigh_in_g: null,
  });
});

it('keeps the whole 12.7 g through Change, No, unknown split and Save change in four taps', async () => {
  const saved = loggedWithAnswer.saved!;
  await open(
    { use: 'change', printId: 'print' },
    {
      ...loggedWithAnswer,
      end: { ...loggedWithAnswer.end, earliest_at: null, is_seen: false },
      saved: {
        ...saved,
        lines: [
          { ...saved.lines[0], grams: '12.7', after_weigh_in_g: null, part_after_unknown: true },
        ],
      },
    },
    { ...byHand, started_at: null, ended_after: null },
  );
  radios()[1].click();
  await settle();
  expect(gramsField().value).toBe('');
  await press('Clear earlier amount');
  await answerPreviews();
  await press('Save change');
  await answerPreviews();
  const [change] = saves();
  expect(Number(change.request.body.lines[0].grams)).toBe(12.7);
  expect(change.request.body.lines[0].part_after_unknown).toBe(true);
});

const counted = {
  ...question(AT_18_12),
  weigh_in_id: 'scale',
  counted_after: true,
  first_part_g: null,
};

async function openCounted(use: 'log' | 'change') {
  const shown = facts({
    said: 'by_hand',
    end: { ended_by: null, earliest_at: null, is_seen: false },
    lines: [{ ...line, question: counted, line_id: use === 'change' ? 'allocation' : null }],
  });

  if (use === 'log') {
    await open(log, shown);
    await settle(AFTER_TYPING_MS);
    const [initial] = previews(LOG + '/preview');
    initial.flush(effect());
    await settle();
    expect(element.textContent).toContain('Black A goes from 183 g to 179 g.');
  } else {
    const saved = loggedWithAnswer.saved!;
    await open(
      { use, printId: 'print' },
      {
        ...shown,
        saved: {
          ...saved,
          lines: [
            { ...saved.lines[0], line_id: 'allocation', grams: '12.7', after_weigh_in_g: null },
          ],
        },
      },
      { ...byHand, started_at: null, ended_after: null },
    );
  }

  expect(radios()).toHaveLength(0);
  const grams = gramsField().value;
  element.querySelector<HTMLButtonElement>('app-filament-line .link')!.click();
  await settle();
  expect(element.textContent).toContain('Was the print done when you weighed it?');
  expect(radios().map((radio) => radio.checked)).toEqual([false, true, false]);
  expect(document.activeElement).toBe(radios()[1]);
  expect(element.querySelector('app-times-fields')!.closest('details')!.open).toBe(false);
  expect(gramsField().value).toBe(grams);
}

it.each(['log', 'change'] as const)(
  'Change focuses the counted weighing inline and previews and saves its answer in %s',
  async (use) => {
    await openCounted(use);
    radios()[0].click();
    await settle(AFTER_TYPING_MS);
    expect(radios().map((radio) => radio.checked)).toEqual([true, false, false]);
    const [preview] = use === 'log' ? previews(LOG + '/preview') : previews();
    const [sent] = preview.request.body.lines;
    expect(sent).toMatchObject({
      grams: use === 'log' ? '4.00' : '12.70',
      weigh_in_id: 'scale',
      after_weigh_in_g: '0',
      part_after_unknown: false,
    });
    const result = effect();
    result.spools[0].after_g = '183';
    preview.flush(result);
    await settle();
    expect(element.textContent).toContain('Black A stays at 183 g.');
    await press(use === 'log' ? 'Save as good' : 'Save change');
    const saved = use === 'log' ? http.expectOne(LOG) : saves()[0];
    expect(saved.request.body.lines).toStrictEqual([sent]);
  },
);

it('opening Change without answering leaves the logged line and its estimate untouched', async () => {
  await openCounted('log');
  await settle(AFTER_TYPING_MS);
  expect(previews(LOG + '/preview')).toEqual([]);
  await press('Save as good');
  previews(LOG + '/preview').forEach((request) => request.flush(effect()));
  await settle();
  expect(http.expectOne(LOG).request.body.lines).toStrictEqual([
    { spool_id: 'black-a', channel: 1, grams: '4.00', provenance: 'slicer' },
  ]);
});

it('opening the counted weighing alone leaves a saved print unchanged', async () => {
  await openCounted('change');
  await settle(AFTER_TYPING_MS);
  expect(previews()).toEqual([]);
  await press('Save change');
  expect(saves()).toEqual([]);
});

it('accepts an explicit tap on the preselected No and keeps the saved total', async () => {
  await openCounted('change');
  radios()[1].click();
  await settle(AFTER_TYPING_MS);
  expect(gramsField().value).toBe('');
  expect(element.textContent).toContain('Used after 18:12');
  const [preview] = previews();
  expect(preview.request.body.lines).toStrictEqual([requests.lines['without-no']]);
  preview.flush(effect());
  await settle();
  await press('Save change');
  expect(saves()[0].request.body.lines).toStrictEqual([requests.lines['without-no']]);
});

it('opens only the chosen line and sends I don’t know only for its weighing', async () => {
  await open(
    log,
    facts({
      said: 'by_hand',
      lines: [
        { ...line, question: counted },
        { ...line, spool: blackC, question: { ...counted, weigh_in_id: 'scale-c' } },
      ],
    }),
  );
  const [first, second] = element.querySelectorAll('app-filament-line');
  second.querySelector<HTMLButtonElement>('.link')!.click();
  await settle();
  expect(first.querySelector('fieldset')).toBeNull();
  expect(second.contains(document.activeElement)).toBe(true);
  radios()[2].click();
  await settle(AFTER_TYPING_MS);
  const [preview] = previews(LOG + '/preview');
  const [untouched, changed] = preview.request.body.lines;
  expect(untouched).toStrictEqual({
    spool_id: 'black-a',
    channel: 1,
    grams: '4.00',
    provenance: 'slicer',
  });
  expect(changed).toMatchObject({
    spool_id: 'black-c',
    grams: '4.00',
    weigh_in_id: 'scale-c',
    after_weigh_in_g: null,
    part_after_unknown: true,
  });
  preview.flush(effect());
  await settle();
  await press('Save as good');
  expect(http.expectOne(LOG).request.body.lines).toStrictEqual([untouched, changed]);
});
