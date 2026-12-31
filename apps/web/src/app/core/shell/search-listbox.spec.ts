import { TestBed } from '@angular/core/testing';

import { SearchListbox } from './search-listbox';

describe('a suggestion with a picture', () => {
  it('shows the file icon when the picture doesn’t load', async () => {
    const fixture = TestBed.createComponent(SearchListbox);
    const row = { id: 'comb', label: 'Cable comb', pictureUrl: '/missing' };

    fixture.componentRef.setInput('listId', 'list');
    fixture.componentRef.setInput('groups', [{ label: null, rows: [row] }]);
    await fixture.whenStable();

    const element = fixture.nativeElement as HTMLElement;

    element.querySelector('img')!.dispatchEvent(new Event('error'));
    await fixture.whenStable();

    expect(element.querySelector('img')).toBeNull();
    expect(element.querySelector('app-icon')).not.toBeNull();
  });
});
