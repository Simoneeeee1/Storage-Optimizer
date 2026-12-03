import { useRef } from 'react';
import { isBackdropPointer } from './dialogDismiss';

export default function useDialogDismiss(onClose) {
  const outsidePointer = useRef(null);
  return {
    onPointerDown(event) {
      outsidePointer.current = isBackdropPointer(event) ? event.pointerId : null;
    },
    onPointerUp(event) {
      const startedOutside = outsidePointer.current === event.pointerId;
      outsidePointer.current = null;
      // Un trascinamento iniziato nel contenuto non deve chiudere la finestra.
      if (startedOutside && isBackdropPointer(event)) onClose();
    },
    onPointerCancel() { outsidePointer.current = null; },
    onCancel(event) {
      event.preventDefault();
      onClose();
    },
  };
}
