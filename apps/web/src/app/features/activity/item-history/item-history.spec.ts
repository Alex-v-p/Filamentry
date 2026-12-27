import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { inputBinding } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { entry } from '../data/test-entries';
import { ItemHistory } from './item-history';

const reserved = entry({
  sentence: [{ type: 'text', text: 'Accepted the plan for NAS enclosure' }],
  items: [
    {
      kind: 'spool',
      id: 'white',
      name: 'White',
      code: 'W-02',
      facts: {},
      sentence: [{ type: 'text', text: 'You reserved 565 g' }],
      detail: [{ type: 'text', text: 'For six plates of NAS enclosure' }],
      is_gone: false,
      corrected_by_event_id: null,
    },
  ],
});

describe('the history of one item', () => {
  it('shows the item’s own sentence and leads to Activity', async () => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });
    const http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(ItemHistory, {
      bindings: [inputBinding('kind', () => 'spool'), inputBinding('id', () => 'white')],
    });

    fixture.detectChanges();

    const request = http.expectOne((sent) => sent.url === '/api/v1/activity');

    expect(request.request.params.get('item_id')).toBe('white');
    request.flush({ items: [reserved], total: 1, limit: 20, offset: 0 });
    await vi.waitFor(() => {
      fixture.detectChanges();
      expect(fixture.nativeElement.textContent).toContain('You reserved 565 g');
    });

    const element = fixture.nativeElement as HTMLElement;

    expect(element.textContent).toContain('For six plates of NAS enclosure');
    expect(element.textContent).not.toContain('Accepted the plan');
    expect(element.querySelector('a')!.getAttribute('href')).toBe('/activity?item=white');
  });
});
