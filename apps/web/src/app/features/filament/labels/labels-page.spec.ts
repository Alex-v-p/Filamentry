import { BreakpointObserver } from '@angular/cdk/layout';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { of } from 'rxjs';

import { FORM_SURFACES } from '../../../shared/ui/forms';
import { Surfaces } from '../../../shared/ui/surface';
import { UnsavedChanges } from '../../../shared/ui/surface/leave-page';
import { list, row } from '../page/test-list';
import { LabelsPage } from './labels-page';

const SPOOL = {
  id: '1',
  code: 'B-01',
  label: 'Black A',
  material: 'PETG',
  colour_name: 'Black',
  tare_g: '200.00',
  tare_is_guess: false,
  label_printed_at: null,
  simulated: false,
  retired_at: null,
};

describe('the labels page', () => {
  let fixture: ComponentFixture<LabelsPage>;

  async function open(): Promise<void> {
    localStorage.clear();
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([]),
        { provide: FORM_SURFACES, useExisting: Surfaces },
        {
          provide: BreakpointObserver,
          useValue: { observe: () => of({ matches: false, breakpoints: {} }) },
        },
      ],
    });
    fixture = TestBed.createComponent(LabelsPage);
    fixture.detectChanges();

    const http = TestBed.inject(HttpTestingController);

    http
      .expectOne((one) => one.url === '/api/v1/filament')
      .flush(list({ items: [row('1', 'Black A')] }));
    http.expectOne((one) => one.url === '/api/v1/spools').flush({ items: [SPOOL], total: 1 });
    await settle();
  }

  async function settle(): Promise<void> {
    await fixture.whenStable();
    fixture.detectChanges();
  }

  const page = () => fixture.nativeElement as HTMLElement;

  const tick = () => page().querySelector<HTMLInputElement>('input[type="checkbox"]')!.click();

  const leaveQuestion = () => TestBed.inject(UnsavedChanges).sentence();

  async function typeFirstFree(value: string): Promise<void> {
    const field = page().querySelector<HTMLInputElement>('#first-free')!;

    field.value = value;
    field.dispatchEvent(new Event('input'));
    await settle();
  }

  it('names the colour on the label in words', async () => {
    await open();

    expect(
      page().querySelector('app-label-printout')?.textContent ?? document.body.textContent,
    ).toContain('Black PETG');
  });

  it('asks before leaving with other choices, and not after going back to the first', async () => {
    await open();

    expect(leaveQuestion()).toBeNull();

    tick();
    await settle();

    expect(leaveQuestion()).toBe('You chose labels that aren’t printed yet.');

    tick();
    await settle();

    expect(leaveQuestion()).toBeNull();
  });

  it('points the unavailable button at why the first free label is wrong', async () => {
    await open();

    await typeFirstFree('30');

    const print = [...page().querySelectorAll('button')].find((one) =>
      one.textContent!.includes('Print 1 label'),
    )!;
    const reason = page().querySelector(`#${print.getAttribute('aria-describedby')}`);

    expect(print.getAttribute('aria-disabled')).toBe('true');
    expect(reason?.textContent).toContain('This sheet has 24 labels');
  });
});
