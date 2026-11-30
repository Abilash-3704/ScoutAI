import { CircleCheckIcon, InfoIcon, OctagonXIcon, TriangleAlertIcon } from "lucide-react"
import { Toaster as Sonner, type ToasterProps } from "sonner"

/** Pass as the second argument of `toast.error`: errors linger so they can be read. */
export const ERROR_TOAST = { duration: 6000 }

const Toaster = ({ ...props }: ToasterProps) => (
  <Sonner
    theme="system"
    position="bottom-right"
    duration={4000}
    closeButton
    className="toaster group"
    icons={{
      success: <CircleCheckIcon className="size-4 text-ok" />,
      info: <InfoIcon className="size-4 text-ink-soft" />,
      warning: <TriangleAlertIcon className="size-4" />,
      error: <OctagonXIcon className="size-4 text-danger" />,
    }}
    style={
      {
        "--normal-bg": "var(--popover)",
        "--normal-text": "var(--popover-foreground)",
        "--normal-border": "var(--border)",
        "--border-radius": "var(--radius)",
      } as React.CSSProperties
    }
    {...props}
  />
)

export { Toaster }
