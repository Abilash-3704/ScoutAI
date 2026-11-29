import { render } from "@testing-library/react";
import type { ReactElement } from "react";

import { ToastProvider } from "./Toast";

/** Render a component that uses toasts, inside the provider App normally supplies. */
export const renderWithToasts = (ui: ReactElement) => render(ui, { wrapper: ToastProvider });
