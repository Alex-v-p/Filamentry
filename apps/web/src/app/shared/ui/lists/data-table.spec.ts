import { Component, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { DataTable, TableColumn } from './data-table';
import { ListToolbar } from './list-toolbar';
import { createSelection } from './selection';
import { SortState } from './sorting';

interface Model {
  id: string;
  time: string | null;
}

@Component({
  imports: [DataTable, ListToolbar],
  template: `
    <app-list-toolbar label="Selected models" form="desktop" [selection]="selection" />

    <app-data-table
      caption="Models"
      form="table"
      [columns]="columns"
      [rows]="rows"
      [rowId]="id"
      [rowName]="id"
      [phoneLine]="id"
      [selection]="selection"
      [sort]="sort()"
      (sortChange)="sort.set($event)"
    />

    <app-data-table
      caption="Models on a phone"
      form="list"
      [columns]="columns"
      [rows]="rows"
      [rowId]="id"
      [rowName]="id"
      [phoneLine]="id"
      [selection]="phoneSelection"
      [total]="212"
      (selectAllFound)="selectAllFound()"
    />
  `,
})
class Host {
  readonly selection = createSelection();

  readonly phoneSelection = createSelection();

  readonly sort = signal<SortState>({ key: 'id', direction: 'asc' });

  readonly columns: TableColumn<Model>[] = [
    { key: 'id', title: 'Model', sort: 'name' },
    { key: 'time', title: 'Print time', sort: 'duration', text: (model) => model.time },
  ];

  readonly rows: Model[] = [
    { id: 'Comb', time: '1 h' },
    { id: 'Hook', time: null },
  ];

  readonly id = (model: Model) => model.id;

  selectAllFound(): void {
    this.phoneSelection.selectAll(['Comb', 'Hook', 'Guard']);
  }
}

async function setup() {
  TestBed.configureTestingModule({ providers: [provideRouter([])] });

  const fixture = TestBed.createComponent(Host);
  const element = fixture.nativeElement as HTMLElement;

  await fixture.whenStable();

  const all = <Found extends Element = HTMLElement>(selector: string) => [
    ...element.querySelectorAll<Found>(selector),
  ];
  const click = async (target: HTMLElement) => {
    target.click();
    await fixture.whenStable();
  };

  return { fixture, host: fixture.componentInstance, all, click };
}

describe('DataTable', () => {
  it('writes a missing value as Unknown', async () => {
    const { all } = await setup();

    expect(all('tbody tr:first-child td')[0].textContent?.trim()).toBe('1 h');
    expect(all('tbody tr:last-child td')[0].textContent?.trim()).toBe('Unknown');
  });

  it('announces the order after a click on a header', async () => {
    const { all, click } = await setup();

    await click(all('thead button')[1]);

    expect(all('thead th')[1].getAttribute('aria-sort')).toBe('descending');
    expect(all('[role="status"]')[0].textContent).toBe('Sorted by print time, longest first');
  });

  it('selects the page and ends with Escape, back on Select', async () => {
    const { fixture, host, all, click } = await setup();
    const select = all('button').find((button) => button.textContent?.trim() === 'Select')!;

    document.body.append(fixture.nativeElement);
    await click(select);
    await click(all('thead input')[0]);
    expect(host.selection.count()).toBe(2);

    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
    await fixture.whenStable();

    expect(host.selection.selecting()).toBe(false);
    expect(host.selection.count()).toBe(0);
    expect(document.activeElement).toBe(select);

    fixture.nativeElement.remove();
  });

  it('takes all rows of the page on a phone, then everything found', async () => {
    const { fixture, host, all, click } = await setup();
    const button = (text: string) =>
      all('button').find((candidate) => candidate.textContent?.trim() === text)!;

    document.body.append(fixture.nativeElement);
    host.phoneSelection.start();
    await fixture.whenStable();

    await click(button('Select all 2'));
    expect(host.phoneSelection.count()).toBe(2);

    await click(button('Select all 212'));
    expect(host.phoneSelection.count()).toBe(3);
    expect(document.activeElement).toBe(button('Clear these 2'));

    await click(button('Clear these 2'));
    expect([...host.phoneSelection.ids()]).toEqual(['Guard']);
    expect(button('Select all 2')).toBeDefined();

    fixture.nativeElement.remove();
  });

  it('moves the focus to the bar when "Select" goes away', async () => {
    const { fixture, all, click } = await setup();
    const select = all('button').find((button) => button.textContent?.trim() === 'Select')!;

    document.body.append(fixture.nativeElement);
    select.focus();
    await click(select);

    expect(document.activeElement).toBe(all('[role="region"]')[0]);

    fixture.nativeElement.remove();
  });

  it('ticks a row of the phone list on a tap anywhere while selecting', async () => {
    const fixture = TestBed.createComponent(Host);
    const { phoneSelection } = fixture.componentInstance;

    phoneSelection.start();
    await fixture.whenStable();

    const row = (fixture.nativeElement as HTMLElement).querySelector<HTMLElement>('li')!;

    row.querySelector<HTMLElement>('[data-row-name]')!.click();
    expect([...phoneSelection.ids()]).toEqual(['Comb']);

    // The tick box itself must not tick twice.
    row.querySelector('input')!.click();
    expect(phoneSelection.count()).toBe(0);
  });
});
