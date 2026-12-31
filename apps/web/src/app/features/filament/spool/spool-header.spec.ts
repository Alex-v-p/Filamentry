import { HttpTestingController } from '@angular/common/http/testing';
import { inputBinding } from '@angular/core';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { Router } from '@angular/router';

import { cleanUpPage, openPanes, settle } from '../../../shared/ui/surface/surface-testing';
import { press, setUpOrganise } from '../../library/select/organise-testing';
import { SpoolHeader } from './spool-header';
import { spoolData } from './test-spool';

const RETIRED = '2026-01-14T12:00:00Z';

describe('deleting a spool for good', () => {
  let http: HttpTestingController;

  let fixture: ComponentFixture<SpoolHeader>;

  /** The text of the menu behind "More for Black A". */
  async function openMenu(page: Parameters<typeof spoolData>[0]): Promise<string> {
    const { page: figures } = spoolData(page);
    const spool = { id: 'black-a', label: 'Black A', colour_hex: null };

    fixture = TestBed.createComponent(SpoolHeader, {
      bindings: [inputBinding('data', () => ({ page: figures, spool }))],
    });
    document.body.append(fixture.nativeElement as HTMLElement);
    await settle();

    (fixture.nativeElement as HTMLElement)
      .querySelector<HTMLElement>('[aria-label="More for Black A"]')!
      .click();
    await settle();

    return openPanes()
      .map((pane) => pane.textContent)
      .join(' ');
  }

  beforeEach(async () => {
    sessionStorage.clear();
    http = await setUpOrganise();
  });

  afterEach(() => {
    (fixture.nativeElement as HTMLElement).remove();
    cleanUpPage();
  });

  it('is offered only when the server says that the spool can be deleted', async () => {
    const menu = await openMenu({ retired_at: RETIRED, can_be_deleted: false });

    expect(menu).toContain('Print a label');
    expect(menu).not.toContain('Delete for good');
  });

  it('asks first, sends a key and goes to the used up spools', async () => {
    const navigate = vi.spyOn(TestBed.inject(Router), 'navigate').mockResolvedValue(true);

    await openMenu({ retired_at: RETIRED, can_be_deleted: true });
    await press('Delete for good');
    http.expectNone((request) => request.method === 'DELETE');

    await press('Delete Black A');

    const request = http.expectOne((one) => one.method === 'DELETE');

    expect(request.request.url).toBe('/api/v1/filament/spools/black-a');
    expect(request.request.headers.get('Idempotency-Key')).toBeTruthy();
    expect(navigate).not.toHaveBeenCalled();

    request.flush({ spool_id: 'black-a' });
    await settle();

    expect(navigate).toHaveBeenCalledExactlyOnceWith(['/filament'], {
      queryParams: { usedup: '1' },
    });
  });
});
