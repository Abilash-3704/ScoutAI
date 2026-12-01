import { useEffect, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ERROR_TOAST } from "@/components/ui/sonner";

type Status = { connected: false } | { connected: true; account: string; connected_at: string };

type FailedSync = { id: number; company: string; domain: string; error: string | null };

const goTo = (url: string) => window.location.assign(url);

/** Settings card: connect or disconnect HubSpot. Optional; Scout works fully without it. */
export function Integrations({ navigate = goTo }: { navigate?: (url: string) => void }) {
  const [status, setStatus] = useState<Status | null>(null);
  const [failed, setFailed] = useState<FailedSync[]>([]);

  const loadFailed = () =>
    fetch("/api/v1/integrations/hubspot/syncs?status=failed")
      .then((r) => (r.ok ? r.json() : []))
      .then((rows) => setFailed(Array.isArray(rows) ? rows : []))
      .catch(() => setFailed([]));

  useEffect(() => {
    // HubSpot sends the browser back to /?hubspot=connected|failed.
    const outcome = new URLSearchParams(window.location.search).get("hubspot");
    if (outcome) {
      window.history.replaceState(null, "", window.location.pathname);
      if (outcome === "connected") toast.success("HubSpot is connected");
      else toast.error("HubSpot was not connected. Try again.", ERROR_TOAST);
    }
    fetch("/api/v1/integrations/hubspot")
      .then((r) => (r.ok ? r.json() : { connected: false }))
      .then((s: Status) => {
        setStatus(s);
        if (s.connected) loadFailed();
      })
      .catch(() => toast.error("Could not load your integrations", ERROR_TOAST));
  }, []);

  async function connect() {
    const r = await fetch("/api/v1/integrations/hubspot", { method: "POST" });
    const body = await r.json().catch(() => null);
    if (!r.ok || !body?.authorize_url) {
      toast.error(typeof body?.detail === "string" ? body.detail : "Could not start the HubSpot connection", ERROR_TOAST);
      return;
    }
    navigate(body.authorize_url);
  }

  async function retry(id: number) {
    const r = await fetch(`/api/v1/integrations/hubspot/syncs/${id}/retry`, { method: "POST" });
    if (!r.ok) toast.error("Could not retry the sync", ERROR_TOAST);
    else if ((await r.json().catch(() => null))?.status === "synced") toast.success("Sent to HubSpot");
    await loadFailed();
  }

  async function disconnect() {
    const r = await fetch("/api/v1/integrations/hubspot", { method: "DELETE" });
    if (!r.ok) {
      toast.error("Could not disconnect HubSpot", ERROR_TOAST);
      return;
    }
    setStatus({ connected: false });
    setFailed([]);
    toast.success("Disconnected HubSpot");
  }

  return (
    <Card>
      <h3 className="mb-2 text-xl">Integrations</h3>
      <p className="mb-3 text-sm text-ink-soft">
        Optional. With HubSpot connected, approved Accounts can be added to your CRM. Scout works fully
        without it, and disconnecting removes the stored access.
      </p>
      <div className="flex items-center justify-between text-sm">
        <span>
          <span className="font-medium">HubSpot</span>{" "}
          <span className="text-ink-soft">
            {status?.connected ? `Connected to ${status.account}` : "Not connected"}
          </span>
        </span>
        {status?.connected ? (
          <Button variant="outline" onClick={disconnect}>
            Disconnect HubSpot
          </Button>
        ) : (
          <Button onClick={connect} disabled={status === null}>
            Connect HubSpot
          </Button>
        )}
      </div>
      {status?.connected && failed.length > 0 && (
        <div className="mt-4 border-t pt-3 text-sm">
          <p className="mb-2 font-medium">Not sent to HubSpot yet</p>
          <ul className="space-y-2">
            {failed.map((f) => (
              <li key={f.id} className="flex items-center justify-between gap-3">
                <span>
                  {f.company} <span className="text-ink-soft">{f.error}</span>
                </span>
                <Button variant="outline" onClick={() => retry(f.id)}>
                  Retry
                </Button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </Card>
  );
}
