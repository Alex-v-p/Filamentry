/** Timing and print use never stand between the scale and Save. */
import type { PanelButton, WeighState } from './weigh-view-types';

export function buttonsOf(state: WeighState): PanelButton[] {
  const { preview, printId, words } = state;
  const isForPrint = printId !== null;
  const save: PanelButton = {
    action: 'save',
    label: words?.save ?? (isForPrint ? 'Use this weight' : 'Save weight'),
    primary: true,
  };
  const cancel: PanelButton = { action: 'cancel', label: words?.cancel ?? 'Cancel' };
  const always = isForPrint || words !== null;

  switch (preview?.question) {
    case 'below_empty':
      return [
        save,
        { action: 'change_tare', label: 'Change the empty weight' },
        { action: 'pick_spool', label: 'Pick another spool' },
        ...(always ? [cancel] : []),
      ];
    case 'heavier':
      return [
        save,
        { action: 'weigh_again', label: 'Weigh again' },
        { action: 'pick_spool', label: 'Pick another spool' },
        ...(always ? [cancel] : []),
      ];
  }

  if (always || preview?.question === 'short' || preview?.question === 'unconfirmed_prints') {
    return [save, cancel];
  }

  return [save, { action: 'next', label: 'Save and weigh next', phoneLabel: 'Save & weigh next' }];
}
