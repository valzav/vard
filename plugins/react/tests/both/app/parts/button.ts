import type { ReactNode } from "react";
import type { Events } from "../../generated/events";
import type { ButtonProps } from "../../generated/parts";

export declare function Button<Event extends keyof Events>(props: ButtonProps<Event>): ReactNode;
