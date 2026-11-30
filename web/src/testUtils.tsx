import { render } from "@testing-library/react";
import type { ReactElement } from "react";

import { Toaster } from "@/components/ui/sonner";

/** Render a component that raises toasts, next to the <Toaster /> App normally mounts. */
export const renderWithToaster = (ui: ReactElement) =>
  render(
    <>
      {ui}
      <Toaster />
    </>,
  );
