import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { AiState } from '../../core/ai/ai-state';
import { Viewport } from '../../core/shell/viewport';
import { SettingsListPage } from './settings-list-page';

describe('the AI line in phone settings', () => {
  it.each([
    ['ready', true, 'On'],
    ['switched_off', false, 'Off'],
    ['not_configured', false, 'Not set up'],
    ['unreachable', true, 'AI doesn’t answer'],
  ])('uses the effective state for %s', (state, aiOn, label) => {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([]),
        { provide: Viewport, useValue: { isPhone: signal(true) } },
        {
          provide: AiState,
          useValue: { settings: { data: signal({ ai_on: aiOn, node: { state } }) } },
        },
      ],
    });

    const fixture = TestBed.createComponent(SettingsListPage);
    fixture.detectChanges();

    const page = fixture.nativeElement as HTMLElement;
    const ai = page.querySelector('a[href$="#ai"]');
    expect(ai?.querySelector('.b')?.textContent?.trim()).toBe('AI');
    expect(ai?.querySelector('.s')?.textContent?.trim()).toBe(label);
  });
});
