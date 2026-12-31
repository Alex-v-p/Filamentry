/** The weigh panel in a test: what the owner does with it, and what the server answers. */
import { provideHttpClient } from '@angular/common/http';
import {
  HttpTestingController,
  TestRequest,
  provideHttpClientTesting,
} from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { By } from '@angular/platform-browser';
import { provideRouter } from '@angular/router';
import { expect, vi } from 'vitest';

import { fakeSaving, forgetKeptSaves } from '../../../core/saves/save-testing';
import { FakeSurfaces } from '../../../shared/ui/forms/fake-surfaces';
import { Surfaces } from '../../../shared/ui/surface';
import { SpoolPicker } from '../picker/spool-picker';
import { WeighPanel } from './weigh-panel';
import { preview, spoolRef } from './weigh-testing';
import type { WeighPreview } from './weigh-types';

export const saveUrl = (spoolId = 'spool-b') => `/api/v1/filament/spools/${spoolId}/weigh-ins`;

export const NEXT_URL = '/api/v1/filament/weigh/next';

/** Longer than the wait for a preview, and for a question to show. */
const AFTER_TYPING_MS = 600;

/** With fake timers, because the panel waits a while after every key and refreshes by itself. */
export function setUpWeighing() {
  const saving = fakeSaving();

  vi.useFakeTimers();

  TestBed.configureTestingModule({
    providers: [
      provideRouter([]),
      provideHttpClient(),
      provideHttpClientTesting(),
      { provide: Surfaces, useExisting: FakeSurfaces },
      ...saving.providers,
    ],
  });

  return saving;
}

export function cleanUpWeighing(): void {
  forgetKeptSaves();
  vi.useRealTimers();
}

/** For what follows a change by itself, such as the focus. */
const DRAWING_MS = 20;

export class WeighPanelPage {
  readonly http = TestBed.inject(HttpTestingController);

  readonly fixture: ComponentFixture<WeighPanel> = TestBed.createComponent(WeighPanel);

  readonly element = this.fixture.nativeElement as HTMLElement;

  finished = 0;

  static async open(): Promise<WeighPanelPage> {
    const page = new WeighPanelPage();

    page.fixture.componentInstance.finished.subscribe(() => page.finished++);
    page.fixture.componentRef.setInput('spoolId', 'spool-b');
    await page.settle();

    return page;
  }

  get weight(): HTMLInputElement {
    return this.element.querySelector('#weigh-weight')!;
  }

  get radios(): HTMLInputElement[] {
    return [...this.element.querySelectorAll<HTMLInputElement>('input[type=radio]')];
  }

  get spoolPicker(): SpoolPicker {
    return this.fixture.debugElement.query(By.directive(SpoolPicker)).componentInstance;
  }

  async settle(ms = 0): Promise<void> {
    await vi.advanceTimersByTimeAsync(ms);
    this.fixture.detectChanges();
    await vi.advanceTimersByTimeAsync(DRAWING_MS);
  }

  /** Types without waiting for anything. */
  enter(value: string, input = this.weight): void {
    input.value = value;
    input.dispatchEvent(new Event('input', { bubbles: true }));
  }

  async type(value: string): Promise<void> {
    this.enter(value);
    await this.settle(AFTER_TYPING_MS);
  }

  async weigh(value: string, answer: WeighPreview = preview()): Promise<void> {
    await this.type(value);
    await this.answerPreview(answer);
  }

  async answerPreview(body: WeighPreview, spoolId?: string): Promise<void> {
    this.http.expectOne(`${saveUrl(spoolId)}/preview`).flush(body);
    await this.settle();
  }

  async choose(index: number): Promise<void> {
    const timing = this.radios[index].closest('details');
    if (timing && !timing.open) {
      timing.querySelector('summary')!.click();
    }
    this.radios[index].click();
    await this.settle(AFTER_TYPING_MS);
  }

  async press(label: string): Promise<void> {
    const buttons = [...this.element.querySelectorAll('button')];

    buttons.find((button) => button.textContent?.trim().startsWith(label))!.click();
    await this.settle();
  }

  async pressEnter(): Promise<void> {
    this.weight.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
    await this.settle();
  }

  async pick(spoolId: string, label: string): Promise<void> {
    this.spoolPicker.picked.emit({ kind: 'spool', spool: spoolRef({ id: spoolId, label }) });
    await this.settle(AFTER_TYPING_MS);
  }

  /** The one save that is on its way. */
  save(spoolId?: string): TestRequest {
    return this.http.expectOne(saveUrl(spoolId));
  }

  saves(): TestRequest[] {
    return this.http.match(({ method, url }) => method === 'POST' && url.endsWith('/weigh-ins'));
  }

  async askAnotherQuestion(save: TestRequest, changed: WeighPreview): Promise<void> {
    save.flush(
      {
        code: 'question_changed',
        detail: 'Another question.',
        context: { preview: changed },
        about_key: true,
      },
      { status: 409, statusText: 'Conflict' },
    );
    await this.settle();
  }

  /** The one request to this address that nobody dropped: a closed dialog leaves its own. */
  private waiting(url: string): TestRequest {
    const requests = this.http.match(url).filter((request) => !request.cancelled);

    expect(requests).toHaveLength(1);

    return requests[0];
  }

  /** What the panel reads of the spool itself. */
  async answerFacts(savedTareG: string | null): Promise<void> {
    this.waiting('/api/v1/spools/spool-b').flush({
      label: 'Black B',
      simulated: false,
      saved_tare_g: savedTareG,
      tare_is_guess: false,
      tare_copied_from: null,
    });
    this.waiting('/api/v1/filament/spools/spool-b').flush({ slot: null });
    await this.settle();
  }
}

export const keyOf = ({ request }: TestRequest) => request.headers.get('Idempotency-Key');
