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

  it.each(['1.234 g', '1.234 grams', '1.234 g.', '1,234 GRAM.', '1.234grams.'])(
    'keeps milligrams when entering %s',
    async (value) => {
      await type('Grams of Black PETG', value);
      const [estimate] = fixture.componentInstance.read()!;
      expect(estimate.channels[0].grams).toBe('1.234');
    },
  );

  it('keeps an empty field unknown, never 0', async () => {
    await type('Grams of Black PETG', '12,5');
    await type('Minutes', '90');

    const [estimate] = fixture.componentInstance.read()!;

    expect(estimate.channels.map((channel) => channel.grams)).toEqual(['12.50', null]);
    expect(estimate.duration_s).toBe(5400);
    expect(fixture.componentInstance.isChanged()).toBe(true);
  });

  it('shows whole grams plainly and keeps milligrams when only the time changes', async () => {
    const plate = { ...PLATE, key: 'plate-2' };
    fixture.componentRef.setInput('typed', [
      {
        plate: plate.key,
        channels: [
          { ...plate.colours[0], grams: '15.00' },
          { ...plate.colours[1], grams: '1234.567' },
        ],
        not_used: [],
        duration_s: null,
        grams_include_waste: null,
      },
    ]);
    fixture.componentRef.setInput('plates', [plate]);
    await fixture.whenStable();

    const inputs: HTMLInputElement[] = [
      ...fixture.nativeElement.querySelectorAll('input[inputmode=decimal]'),
    ];
    expect(inputs.map((field) => field.value)).toEqual(['15', '1234.567']);
    expect(fixture.componentInstance.isChanged()).toBe(false);
    await type('Minutes', '20');
    const [saved] = fixture.componentInstance.read()!;
    expect(saved.duration_s).toBe(1200);
    expect(saved.channels.map((channel) => channel.grams)).toEqual(['15.00', '1234.567']);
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
