import { HttpTestingController } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { Surfaces } from '../../../shared/ui/surface';
import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import { Toasts } from '../../../shared/ui/toast';
import {
  answer,
  button,
  dialogText,
  press,
  setUpOrganise,
  toastText,
} from '../../library/select/organise-testing';
import { hold, spoolData } from '../spool/test-spool';
import { amount } from '../text/test-amounts';
import { spoolRef } from '../weigh/weigh-testing';
import { openLateSwapDialog } from './late-swap-dialog';

const PREVIEW = '/api/v1/filament/slots/late-swap/preview';

const blackA = spoolRef({ id: 'spool-a', label: 'Black A' });
const blackC = spoolRef({ id: 'spool-c', label: 'Black C' });

describe('the question about a swap that was entered late', () => {
  let http: HttpTestingController;

  /** Opens it, with what is on Black C after the move and what holds filament on it. */
  async function open(
    after: Parameters<typeof amount>[0],
    holds: ReturnType<typeof hold>[] = [],
  ): Promise<string> {
    openLateSwapDialog(TestBed.inject(Surfaces), {
      prints: [
        {
          attempt_id: 'print-1',
          name: 'Test clip',
          started_at: '2026-01-15T09:00:00Z',
          grams: '6',
          settlement_number: 1,
          from_spool: blackA,
          channel: 1,
        },
      ],
      toSpool: blackC,
      since: 'Black C was in slot 1 since 18:00.',
      startsSeenAtMs: null,
    });

    await settle();
    const [asked] = http.match((request) => request.url === PREVIEW);
    expect(asked.request.params.getAll('channel')).toEqual(['1']);
    asked.flush({
      moved: ['print-1'],
      left_out: [],
      event_ids: [],
      spools: [
        { spool: blackA, before: amount({ net_g: '186' }), after: amount({ net_g: '192' }) },
        {
          spool: blackC,
          before: amount({ net_g: '176' }),
          after: amount({ net_g: '170', reserved_g: '162', short_g: '0', ...after }),
        },
      ],
    });
    await answer(http, '/api/v1/filament/spools/spool-c', spoolData({ spool: blackC, holds }).page);

    return dialogText().replace(/\s+/g, ' ');
  }

  beforeEach(async () => {
    sessionStorage.clear();
    http = await setUpOrganise();
  });

  afterEach(cleanUpPage);

  it('gives both spools before and after, and says that the plan fits', async () => {
    const text = await open({});

    expect(text).toContain('Black A 186 g becomes 192 g');
    expect(text).toContain('Black C 176 g becomes 170 g');
    expect(text).toContain('Your plan: Still fits, Black C needs 162 g');
    expect(text).not.toContain('is using Black C');
  });

  it('names the running print that holds the whole spool', async () => {
    const running = hold({ held_as: 'whole_spool', phase: 'running', label: 'Two-tone label' });

    expect(await open({}, [running])).toContain(
      'Still fits, Black C needs 162 g, but Two-tone label is using Black C. Weigh it after the print.',
    );
  });

  it('says once how much is short', async () => {
    expect(await open({ short_g: '12' })).toContain('Your plan: 12 g short on Black C');
  });

  it('says that a shortage is only a lower bound', async () => {
    const text = await open({
      certainty: 'at_most',
      is_upper_bound: true,
      short_g: '12',
      short_is_at_least: true,
    });

    expect(text).toContain('Your plan: At least 12 g short on Black C');
  });

  it('never says plainly that it fits when colour-change waste is missing', async () => {
    expect(await open({ reserved_misses_waste: true })).toContain(
      'Your plan: Still fits, without colour-change waste. Weigh it after the print.',
    );
  });

  it('says nothing about the plan while the grams of a print are unknown', async () => {
    const text = await open({
      certainty: 'at_most',
      is_upper_bound: true,
      free_g: null,
      free_unknown_until: 'weighed',
    });

    expect(text).not.toContain('Your plan');
  });

  const SWAP = '/api/v1/filament/slots/late-swap';

  const byHand = (id: string, name: string) => ({
    attempt_id: id,
    name,
    started_at: null,
    grams: '6',
    settlement_number: 1,
    from_spool: blackA,
    channel: null,
  });

  /** Two prints that were logged by hand, so without a slot. */
  async function openTwo(moved: string[], leftOut: string[]): Promise<void> {
    openLateSwapDialog(TestBed.inject(Surfaces), {
      prints: [byHand('print-1', 'Test clip'), byHand('print-2', 'Label')],
      toSpool: blackC,
      since: 'Black C was in slot 1 since 18:00.',
      startsSeenAtMs: null,
    });
    await answer(http, PREVIEW, { moved, left_out: leftOut, event_ids: [], spools: [] });
    await answer(http, '/api/v1/filament/spools/spool-c', spoolData({ spool: blackC }).page);
  }

  it('says that everything moved when nothing was left out', async () => {
    await openTwo(['print-1', 'print-2'], []);
    await press('Move it to Black C');
    await answer(http, SWAP, {
      moved: ['print-1', 'print-2'],
      left_out: [],
      event_ids: ['event-1', 'event-2'],
      spools: [],
    });

    expect(toastText()).toContain('Test clip and Label moved to Black C');
    expect(toastText()).toContain('Undo');
    expect(toastText()).not.toContain('meanwhile');
  });

  it('never says that something moved when the server left it out', async () => {
    await openTwo(['print-1', 'print-2'], []);

    const failed = vi.spyOn(TestBed.inject(Toasts), 'error');
    const succeeded = vi.spyOn(TestBed.inject(Toasts), 'success');

    await press('Move it to Black C');
    await answer(http, SWAP, {
      moved: [],
      left_out: ['print-1', 'print-2'],
      event_ids: [],
      spools: [],
    });

    expect(toastText()).toContain(
      'Test clip and Label aren’t moved: the prints, the slot or Black C changed meanwhile.',
    );
    expect(toastText()).not.toContain('moved to');
    expect(toastText()).not.toContain('Undo');
    expect(failed).toHaveBeenCalledOnce();
    expect(succeeded).not.toHaveBeenCalled();
  });

  it('names what moved and what didn’t', async () => {
    await openTwo(['print-1', 'print-2'], []);
    await press('Move it to Black C');
    await answer(http, SWAP, {
      moved: ['print-1'],
      left_out: ['print-2'],
      event_ids: ['event-1'],
      spools: [],
    });

    expect(toastText()).toContain(
      'Test clip moved to Black C. Label isn’t moved: the print, the slot or Black C changed meanwhile.',
    );
    expect(toastText()).toContain('Undo');
  });

  it('doesn’t offer a move of which the preview says that nothing would move', async () => {
    await openTwo([], ['print-1', 'print-2']);

    expect(dialogText()).toContain('Test clip and Label aren’t moved');
    expect(button('Leave it')).toBeTruthy();
    expect(dialogText()).not.toContain('Move it to');
  });
});
