import { provideHttpClient } from '@angular/common/http';
import {
  HttpTestingController,
  TestRequest,
  provideHttpClientTesting,
} from '@angular/common/http/testing';
import { inputBinding } from '@angular/core';
import { ComponentFixture, TestBed } from '@angular/core/testing';

import { emptyValues } from './add-values';
import { FilamentLeft } from './filament-left';

describe('"Filament left" while adding a spool', () => {
  let http: HttpTestingController;

  let fixture: ComponentFixture<FilamentLeft>;

  const element = () => fixture.nativeElement as HTMLElement;

  const shown = () => element().querySelector('[role="status"]')!.textContent!.trim();

  const tryAgain = () =>
    [...element().querySelectorAll('button')].find((one) => one.textContent!.includes('Try again'));

  function asked(): TestRequest {
    return http.expectOne((request) => request.url === '/api/v1/filament/new-spool/filament-left');
  }

  beforeEach(async () => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    http = TestBed.inject(HttpTestingController);

    const values = {
      ...emptyValues('Black E'),
      howMuch: 'weigh' as const,
      gross: '1214',
      tare: '214',
    };

    fixture = TestBed.createComponent(FilamentLeft, {
      bindings: [inputBinding('values', () => values)],
    });
    await fixture.whenStable();
  });

  it('shows what the server works out, and no amount before that', async () => {
    const request = asked();

    expect(shown()).toBe('');

    request.flush({ net_g: '1000' });
    await fixture.whenStable();

    expect(shown()).toBe('1,000 g');
    expect(tryAgain()).toBeUndefined();
  });

  it('says that there was no answer and asks again', async () => {
    asked().error(new ProgressEvent('error'));
    await fixture.whenStable();

    expect(element().querySelector('[role="alert"]')).not.toBeNull();

    tryAgain()!.focus();
    tryAgain()!.click();
    await fixture.whenStable();
    asked().flush({ net_g: '1000' });
    await fixture.whenStable();

    expect(shown()).toBe('1,000 g');
    expect(element().querySelector('[role="alert"]')).toBeNull();
    // The button went with the message, and the focus went to the answer.
    await vi.waitFor(() =>
      expect(document.activeElement).toBe(element().querySelector('[role="status"]')),
    );
  });
});
