import { TestBed } from '@angular/core/testing';

import { FakeSurfaces } from '../fake-surfaces';
import { FORM_SURFACES } from '../pickers/form-surfaces';
import { SelectField } from './select-field';

const PETG = { value: 'petg', text: 'PETG' };
const PLA = { value: 'pla', text: 'PLA' };

function setup(inputs: Record<string, unknown>) {
  TestBed.configureTestingModule({
    providers: [{ provide: FORM_SURFACES, useExisting: FakeSurfaces }],
  });

  const fixture = TestBed.createComponent(SelectField<string>);
  const set = (values: Record<string, unknown>) => {
    Object.entries(values).forEach(([name, value]) => fixture.componentRef.setInput(name, value));
    fixture.detectChanges();
  };

  set({ label: 'Material', ...inputs });

  return {
    set,
    shown: () => (fixture.nativeElement as HTMLElement).querySelector('button')!.textContent.trim(),
  };
}

describe('SelectField', () => {
  it('shows the current value while its options are not there yet', () => {
    const { set, shown } = setup({
      value: 'petg',
      valueText: 'PETG',
      options: [],
      status: 'loading',
    });

    expect(shown()).toBe('PETG');

    set({ options: [{ ...PETG, text: 'PETG, glycol' }], status: 'ready' });
    expect(shown()).toBe('PETG, glycol');
  });

  it('keeps showing a value that is no longer an option, until another is chosen', () => {
    const { set, shown } = setup({ value: 'petg', options: [PETG, PLA] });

    set({ options: [PLA] });
    expect(shown()).toBe('PETG');

    set({ value: 'pla' });
    expect(shown()).toBe('PLA');

    set({ value: null });
    expect(shown()).toBe('Choose');
  });
});
