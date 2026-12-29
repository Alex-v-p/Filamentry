import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import { SaveActions } from '../saves/save-actions';
import { AlertSnapshotMarks } from './alert-snapshot-marks';
import { ALERT_COUNT } from './shell-sources';

describe('marking the alert snapshot', () => {
  it('keeps the first cutoff and suppresses a second activation while saving', async () => {
    const refresh = vi.fn();
    const refreshCount = vi.fn();
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: ALERT_COUNT, useValue: { count: signal(1), refresh: refreshCount } },
      ],
    });
    const save = vi.spyOn(TestBed.inject(SaveActions), 'run');
    const marks = TestBed.inject(AlertSnapshotMarks);
    const http = TestBed.inject(HttpTestingController);
    const asOf = '2026-01-15T17:31:00Z';
    const origin = document.createElement('button');

    marks.mark(asOf, origin, refresh);
    marks.mark('2026-01-15T17:32:00Z', origin, refresh);

    expect(marks.saving()).toBe(true);
    expect(save).toHaveBeenCalledTimes(1);

    const sent = await vi.waitFor(() => http.expectOne('/api/v1/alerts/seen'));
    expect(sent.request.body).toEqual({ as_of: asOf });
    sent.flush({ changed: 27 });

    await vi.waitFor(() => expect(marks.saving()).toBe(false));
    expect(refresh).toHaveBeenCalledTimes(1);
    expect(refreshCount).toHaveBeenCalledTimes(1);
    http.verify();
  });
});
