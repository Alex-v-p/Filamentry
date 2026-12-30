import { attempt, blackC, facts } from './result-form-testing';
import type { FormContext } from './form-state';
import { formState } from './form-state';
import { startingAnswers } from './result-controller';
import { confirmRequest, logRequest } from './request';
import type { LineAnswer } from './answers';
import { formLineKeys } from './line-values';
import { of } from 'rxjs';
import type { ApiClient } from '../../../core/api/api-client';
import { localMoment } from '../../ui/forms';
import { askAboutWeighings, spoolsToAskAbout, weighingsKey } from './weighing-questions';
import fixtures from './weighing-requests.json';

const time = '2026-01-15T12:00:00Z';

it('covers every combination of stored answer and change exactly once', () => {
  const keys = fixtures.cases.map(([initial, action]) => [initial, action]);
  expect(keys).toStrictEqual(
    ['new', 'without', 'unknown', 'zero', 'amount'].flatMap((initial) =>
      ['unchanged', 'total', 'spool', 'no', 'undo'].map((action) => [initial, action]),
    ),
  );
});

it.each(fixtures.cases)('builds the whole ledger request for %s / %s', (initial, action, key) => {
  const fresh = initial === 'new';
  const after = initial === 'amount' ? '6' : initial === 'zero' ? '0' : null;
  const hasSplit = after !== null || initial === 'unknown';
  const undo = !fresh && action === 'undo';
  const question = {
    weigh_in_id: undo ? 'earlier' : 'scale',
    weighed_at: undo ? '2026-01-15T08:00:00Z' : time,
    effective_weighed_at: undo ? '2026-01-15T08:00:00Z' : time,
    net_g: undo ? '100' : '90',
    seen_running: false,
    first_part_g: null,
    counted_after: !hasSplit && action !== 'no',
  };
  const old = {
    line_id: 'allocation',
    spool_id: 'black-a',
    channel: 1,
    grams: '12.7',
    provenance: 'manual' as const,
    part_after_unknown: initial === 'unknown',
    after_weigh_in_g: after,
    weigh_in_id: hasSplit ? 'scale' : null,
  };
  const line = {
    ...facts().lines[0],
    line_id: fresh ? null : 'allocation',
    origin: 'typed' as const,
    estimate_g: null,
    suggested_g: '12.7',
    question,
  };
  const context: FormContext = {
    input: fresh ? { use: 'log' } : { use: 'change', printId: 'print' },
    facts: facts({
      said: 'by_hand',
      lines: [line],
      end: { ended_by: null, is_seen: false, earliest_at: null },
      saved: fresh
        ? null
        : {
            result: 'good',
            parts: [],
            lines: [old],
            saved_at: '2026-01-15T13:00:00Z',
            before_the_end: false,
          },
    }),
    attempt: fresh
      ? null
      : {
          ...attempt,
          origin: 'manual',
          usage_confirmed: true,
          settlement_number: 1,
          owner_result: 'good',
        },
  };
  const answers = startingAnswers(context.input);
  const edit: LineAnswer = {};
  if (fresh || action === 'total')
    edit.amount = { grams: action === 'total' ? '13' : '12.7', isUnknown: false, after: null };
  if (action === 'spool') edit.spool = blackC;
  if (action === 'no') {
    edit.weighed = { answer: 'no', weighedAt: 'scale' };
    edit.amount = { after: 'scale', isUnknown: true, whole: '12.7' };
  }
  const input = {
    ...answers,
    lines: Object.keys(edit).length ? { [formLineKeys([line])[0]]: edit } : {},
  };
  if (action === 'spool') {
    // The destination has its own reading. No answer was given for it.
    input.weighings = {
      about: weighingsKey(context, input),
      questions: {
        [blackC.spool_id]: {
          ...question,
          weigh_in_id: 'other-scale',
          counted_after: fresh,
        },
      },
    };
  }
  const state = formState(context, input);
  if (undo && hasSplit) {
    expect(state.lines[0].state.weighed).toBeNull();
    expect(state.lines[0].state.grams).toBe('12.70');
  }
  const sent = fresh ? logRequest(context, state, input) : confirmRequest(context, state, input);
  const expected = fixtures.lines[key as keyof typeof fixtures.lines];
  expect(JSON.parse(JSON.stringify(sent))).toStrictEqual({
    ...(fresh ? fixtures.log : fixtures.patch),
    ...(expected ? { lines: [expected] } : {}),
  });
});

it.each(['endAfterWeighing', 'clearTotal', 'startAfterWeighing', 'endProbe'] as const)(
  'builds the saved print request for %s',
  (change) => {
    const timed = change === 'startAfterWeighing' || change === 'endProbe';
    const started = timed ? '2026-01-15T10:00:00Z' : null;
    const ended = timed ? '2026-01-15T13:00:00Z' : null;
    const channel = change === 'endProbe' ? null : 1;
    const question =
      change === 'endAfterWeighing'
        ? null
        : {
            weigh_in_id: 'scale',
            weighed_at: time,
            effective_weighed_at: time,
            net_g: '90',
            seen_running: false,
            first_part_g: null,
          };
    const line = {
      ...facts().lines[0],
      line_id: 'allocation',
      channel,
      origin: 'typed' as const,
      estimate_g: null,
      suggested_g: '12.7',
      question,
    };
    const context: FormContext = {
      input: { use: 'change', printId: 'print' },
      facts: facts({
        said: 'by_hand',
        lines: [line],
        end: { ended_by: ended, is_seen: timed, earliest_at: ended },
        saved: {
          result: 'good',
          parts: [],
          saved_at: '2026-01-15T13:00:00Z',
          before_the_end: false,
          lines: [
            {
              spool_id: 'black-a',
              line_id: 'allocation',
              channel,
              grams: '12.7',
              provenance: 'manual',
              after_weigh_in_g: timed ? '6' : null,
              part_after_unknown: change === 'clearTotal',
              weigh_in_id: question?.weigh_in_id ?? null,
            },
          ],
        },
      }),
      attempt: {
        ...attempt,
        started_at: started,
        origin: 'manual',
        usage_confirmed: true,
        settlement_number: 1,
        owner_result: 'good',
      },
    };
    const answers = { ...startingAnswers(context.input) };
    if (change === 'clearTotal') {
      answers.lines = { [formLineKeys([line])[0]]: { amount: { after: null, isUnknown: true } } };
    } else if (change === 'startAfterWeighing') {
      answers.started = localMoment(Date.parse('2026-01-15T12:30:00Z'));
    } else {
      answers.ended = localMoment(Date.parse('2026-01-15T14:00:00Z'));
    }
    let sent: unknown;
    if (change === 'endProbe') {
      const api = {
        post: (url: string, options: { body: unknown }) => {
          expect(url).toBe('/api/v1/printer/attempts/{attempt_id}/confirm/preview');
          sent = options.body;
          return of({});
        },
      } as unknown as ApiClient;
      askAboutWeighings(api, context, answers, spoolsToAskAbout(context, answers)).subscribe();
    } else {
      sent = confirmRequest(context, formState(context, answers), answers);
    }
    expect(JSON.parse(JSON.stringify(sent))).toStrictEqual(fixtures.changes[change]);
  },
);
