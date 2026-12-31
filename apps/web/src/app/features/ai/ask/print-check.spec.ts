import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import type { components } from '../../../core/api/generated/api';
import { cleanUpPage, setUpSurfaces, settle } from '../../../shared/ui/surface/surface-testing';
import { PrintCheckView } from './print-check';
import type { PrintCheck } from './print-check-words';

const ATTEMPT = 'older-print';
const TAKEN_AT = '2026-01-15T17:00:00Z';
const CHECK: PrintCheck = {
  title: 'possible_problem',
  about: { id: ATTEMPT, type: 'link', kind: 'print', name: 'Clip', code: null, is_demo: false },
  coverage: null,
  earlier_problems: [],
  has_picture: false,
  may_say_nothing_unusual: false,
  ended: {
    name: 'Clip',
    end_seen: true,
    result: 'cancelled',
    owner_result: null,
    first_after_at: '2026-01-15T17:20:00Z',
    last_printing_at: TAKEN_AT,
  },
  not_checked_since: null,
  nothing_new_since: null,
  open_problems: [],
  picture_taken_at: TAKEN_AT,
  printer: {
    ended_at: '2026-01-15T17:20:00Z',
    is_fresh: false,
    last_status_at: '2026-01-15T17:20:00Z',
    percent: 84,
    says: 'idle',
  },
};
const FRAME: components['schemas']['SampleOut'] = {
  id: 'matching-frame',
  attempt_id: ATTEMPT,
  frame_at: TAKEN_AT,
  has_picture: true,
  findings: {},
  looks: 1,
  printer_id: 'printer',
  reason: null,
  sample_output: false,
  sampled_at: TAKEN_AT,
  simulated: false,
  status: 'checked',
};

describe('reopening a print check', () => {
  afterEach(() => cleanUpPage());

  it.each([true, false])(
    'searches older samples before reporting a missing picture (%s)',
    async (retained) => {
      TestBed.configureTestingModule({
        providers: [provideHttpClient(), provideHttpClientTesting()],
      });
      await setUpSurfaces();
      const fixture = TestBed.createComponent(PrintCheckView);
      fixture.componentRef.setInput('check', CHECK);
      fixture.componentRef.setInput('reopened', true);
      fixture.detectChanges();
      await settle();

      const api = TestBed.inject(HttpTestingController);
      const host = fixture.nativeElement as HTMLElement;
      const path = '/api/v1/ai/detection/samples';
      const newer = Array.from({ length: 24 }, (_, i) => ({
        ...FRAME,
        id: `newer-${i}`,
        frame_at: '2026-01-15T17:00:30Z',
      }));

      api.expectOne(`${path}?attempt_id=${ATTEMPT}&limit=24&offset=0`).flush({
        items: newer,
        limit: 24,
        offset: 0,
        total: 25,
      });
      await settle();
      expect(host.textContent).not.toContain('The picture is no longer kept');

      api.expectOne(`${path}?attempt_id=${ATTEMPT}&limit=24&offset=24`).flush({
        items: [{ ...FRAME, has_picture: retained }],
        limit: 24,
        offset: 24,
        total: 25,
      });
      await settle();

      if (retained) {
        expect(host.querySelector('img')?.getAttribute('src')).toBe(`${path}/matching-frame/frame`);
        expect(host.textContent).not.toContain('The picture is no longer kept');
      } else {
        expect(host.querySelector('img')).toBeNull();
        expect(host.textContent).toContain('The picture is no longer kept');
      }

      expect(host.textContent).toContain('Cancelled at 18:20');
      expect(host.textContent).not.toContain('84 %');
      api.verify();
    },
  );
});
