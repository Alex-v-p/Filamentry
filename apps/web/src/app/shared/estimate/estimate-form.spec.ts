import { ComponentFixture, TestBed } from '@angular/core/testing';

import { EstimateForm } from './estimate-form';

const PLATE = {
  key: 'plate-1',
  title: 'Plate 1',
  colours: [
    { channel: 1, colour_name: 'Black', material: 'PETG' },
    { channel: 2, colour_name: 'White', material: 'PETG' },
  ],
};

describe('EstimateForm', () => {
  let fixture: ComponentFixture<EstimateForm>;

  beforeEach(async () => {
    fixture = TestBed.createComponent(EstimateForm);
    fixture.componentRef.setInput('plates', [PLATE]);
    await fixture.whenStable();
  });

  async function type(label: string, value: string): Promise<void> {
    const field: HTMLInputElement = fixture.nativeElement.querySelector(
      `[aria-label="${label}, Plate 1"]`,
    );

    field.value = value;
    field.dispatchEvent(new Event('input'));
    field.dispatchEvent(new Event('blur'));
    await fixture.whenStable();
  }

  it('keeps an empty field unknown, never 0', async () => {
    await type('Grams of Black PETG', '12,5');
    await type('Minutes', '90');

    const [estimate] = fixture.componentInstance.read()!;

    expect(estimate.channels.map((channel) => channel.grams)).toEqual(['12.50', null]);
    expect(estimate.duration_s).toBe(5400);
    expect(fixture.componentInstance.isChanged()).toBe(true);
  });

  it('says which colour is not used', async () => {
    const buttons: HTMLButtonElement[] = [...fixture.nativeElement.querySelectorAll('button')];

    buttons.filter((button) => button.textContent!.trim() === 'Not used')[1].click();
    await fixture.whenStable();
    await type('Grams of Black PETG', '12');

    expect(fixture.componentInstance.read()![0].not_used).toEqual([2]);
  });

  it('refuses "Not used" without grams or a time, which the server can’t take', async () => {
    const buttons: HTMLButtonElement[] = [...fixture.nativeElement.querySelectorAll('button')];

    buttons.filter((button) => button.textContent!.trim() === 'Not used')[1].click();

    expect(fixture.componentInstance.read()).toBeNull();

    await fixture.whenStable();

    expect(fixture.nativeElement.textContent).toContain('Enter the grams of a colour');
  });

  it('refuses 0 grams', async () => {
    await type('Grams of Black PETG', '0');

    expect(fixture.componentInstance.read()).toBeNull();
  });

  it('hands back nothing for a plate about which nothing was said', () => {
    expect(fixture.componentInstance.read()).toEqual([]);
    expect(fixture.componentInstance.isChanged()).toBe(false);
  });
});
