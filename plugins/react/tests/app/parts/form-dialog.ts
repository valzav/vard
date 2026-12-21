import type { ReactNode } from "react";
import type { Events } from "../../generated/events";
import type { FormDialogProps } from "../../generated/parts";

export declare function FormDialog<Record, Event extends keyof Events>(
  props: FormDialogProps<Record, Event>,
): ReactNode;
