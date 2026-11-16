import { useWorkspaceDialog } from "../workspaces/WorkspaceActivity";
import { Children, isValidElement, type ReactNode, type ReactElement } from "react";
import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { ChevronDown, Check } from "lucide-react";

type Option = { value: string; children: ReactNode; disabled?: boolean };
type Props = {
  value: string; onValueChange: (value: string) => void; children: ReactNode;
  id?: string; disabled?: boolean; "aria-label"?: string;
};
/** Shared single-choice menu: keeps selection, focus and keyboard behavior consistent. */
export function Select({ value, onValueChange, children, id, disabled, "aria-label": label }: Props) {
  const [open, setOpen] = useWorkspaceDialog();
  const options = Children.toArray(children).filter(isValidElement) as ReactElement<Option>[];
  const selected = options.find((option) => String(option.props.value) === value);
  return <DropdownMenu.Root open={open} onOpenChange={setOpen}>
    <DropdownMenu.Trigger asChild><button id={id} type="button" disabled={disabled} className="app-select-trigger" aria-label={label}>
      <span>{selected?.props.children ?? "请选择"}</span><ChevronDown size={16} aria-hidden="true" />
    </button></DropdownMenu.Trigger>
    <DropdownMenu.Portal><DropdownMenu.Content className="campus-filter-menu app-select-menu" align="start" sideOffset={6} collisionPadding={12}>
      <DropdownMenu.RadioGroup value={value} onValueChange={onValueChange}>
        {options.map(({ props }) => <DropdownMenu.RadioItem key={props.value} value={String(props.value)} disabled={props.disabled} className="campus-filter-option">
          <span>{props.children}</span><DropdownMenu.ItemIndicator><Check size={16} aria-hidden="true" /></DropdownMenu.ItemIndicator>
        </DropdownMenu.RadioItem>)}
      </DropdownMenu.RadioGroup>
    </DropdownMenu.Content></DropdownMenu.Portal>
  </DropdownMenu.Root>;
}
