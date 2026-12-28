import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { inputBinding } from '@angular/core';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { Toasts } from '../../../shared/ui/toast';
import { amount, weighing } from '../text/test-amounts';
import { SpoolPage } from './spool-page';
import { hold, spoolData } from './test-spool';

const SPOOL = '/api/v1/spools/black-a';

const PAGE = '/api/v1/filament/spools/black-a';

const change = {
  id: 'line-1',
  kind: 'empty_weight_changed',
  happened_at: '2026-01-13T17:40:00Z',
  change_g: '-5',
  left_g: '187',
  left_is_at_most: false,
  used_g: null,
  already_weighed: false,
  gross_g: null,
  tare_g: '205',
  tare_is_guess: false,
  previous_tare_g: '200',
  previous_net_g: null,
  not_counted: null,
  during_attempt_id: null,
  attempt_id: null,
  print_label: null,
  is_estimate: false,
  waste_missing: false,
  note: null,
  undo_event_id: 'event-9',
};

describe('the page of one spool', () => {
  let http: HttpTestingController;

  let fixture: ComponentFixture<SpoolPage>;

  async function answer(url: string, body: object): Promise<void> {
    http.expectOne((request) => request.url === url).flush(body);
    await fixture.whenStable();
    fixture.detectChanges();
  }

  async function open(changes: Parameters<typeof spoolData>[0], items = [change]): Promise<void> {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });
    http = TestBed.inject(HttpTestingController);
    fixture = TestBed.createComponent(SpoolPage, {
      bindings: [inputBinding('id', () => 'black-a')],
    });
    fixture.detectChanges();

    await answer(PAGE, spoolData(changes).page);
    await answer(SPOOL, { id: 'black-a', label: 'Black A' });
    await answer(`${PAGE}/history`, { items, total: items.length });
  }

  const buttonTexts = () =>
    [...(fixture.nativeElement as HTMLElement).querySelectorAll('button')].map((button) =>
      button.textContent!.trim(),
    );

  it('asks for the empty weight that a weighing waits for, not for a guess', async () => {
    await open({
      amount: amount({ certainty: 'unknown', net_g: null }),
      last_weighing: weighing({ empty_weight_missing: true, gross_g: '640', tare_g: null }),
    });

    expect(buttonTexts()).toContain('Enter the empty weight');
    expect(buttonTexts()).not.toContain('Enter a rough amount');
    expect((fixture.nativeElement as HTMLElement).textContent).toContain('640 g with the spool');
  });

  it('shows one Weigh action and omits amounts equal to On the spool', async () => {
    await open({ amount: amount() });

    const page = fixture.nativeElement as HTMLElement;
    expect(
      [...page.querySelectorAll('a, button')].filter((one) => one.textContent.trim() === 'Weigh'),
    ).toHaveLength(1);
    expect(page.textContent).not.toContain('Free to use');
    expect(page.textContent).not.toContain('Expected left');
  });

  it('offers the same confirmation action as the held-spool list', async () => {
    await open({ holds: [hold({ phase: 'ended', print_id: 'desk-hook' })] });

    expect(buttonTexts()).toContain('Confirm print');
  });

  it('keeps the distinct free and expected amounts', async () => {
    await open({ amount: amount({ free_g: '162', expected_left_g: '170', reserved_g: '30' }) });

    const page = fixture.nativeElement as HTMLElement;
    expect(page.querySelector('app-spool-figures')?.textContent).toContain('Free to use');
    expect(page.querySelector('app-spool-figures')?.textContent).toContain('Expected left');
  });

  it('has a single hatch for an unknown amount and no empty history table', async () => {
    await open(
      {
        amount: amount({ certainty: 'unknown', net_g: null, free_g: null, expected_left_g: null }),
      },
      [],
    );

    const page = fixture.nativeElement as HTMLElement;
    expect(page.querySelector('app-spool-figures app-figure app-hatch')).toBeNull();
    expect(page.querySelector('app-share-bar app-hatch')).not.toBeNull();
    expect(page.querySelector('app-spool-history table')).toBeNull();
    expect(page.querySelector('app-spool-history')?.textContent).toContain(
      'No changes recorded yet.',
    );
  });

  it('takes back the change of the empty weight with "Undo the change"', async () => {
    await open({ amount: amount() });

    const link = [...(fixture.nativeElement as HTMLElement).querySelectorAll('button')].find(
      (button) => button.textContent!.trim() === 'Undo the change',
    )!;

    link.click();
    await fixture.whenStable();

    http.expectOne('/api/v1/filament/undo/event-9');
  });

  it('says "Undone" after it, without a button', async () => {
    await open({ amount: amount() });

    const success = vi.spyOn(TestBed.inject(Toasts), 'success');

    [...(fixture.nativeElement as HTMLElement).querySelectorAll('button')]
      .find((button) => button.textContent!.trim() === 'Undo the change')!
      .click();
    await fixture.whenStable();
    http.expectOne('/api/v1/filament/undo/event-9').flush({});
    await vi.waitFor(() => expect(success).toHaveBeenCalledOnce());

    expect(success).toHaveBeenCalledWith('Undone', expect.anything());
    expect(success.mock.calls[0][1]?.action).toBeUndefined();
  });
});
