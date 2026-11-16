import { PetSettings, PetShortcut } from "../mascot/PetControls";

/** Keep existing shell/profile entry points while the companion is frog-only. */
export function FamilyShortcut() {
  return <PetShortcut />;
}

export function FamilyPicker() {
  return <PetSettings />;
}
