import { FormEvent, useEffect, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ERROR_TOAST } from "@/components/ui/sonner";
import { Input } from "@/components/ui/input";
import { Field } from "./ui";

type Token = { id: number; name: string; prefix: string; created_at: string; last_used_at: string | null };

const day = (iso: string) => iso.slice(0, 10);

/** Settings card: personal API tokens that let an agent (Claude, Cursor) use Scout over MCP as this user. */
export function ApiTokens() {
  const [tokens, setTokens] = useState<Token[]>([]);
  const [name, setName] = useState("");
  const [secret, setSecret] = useState<string | null>(null);
  const url = `${window.location.origin}/api/v1/mcp`;

  useEffect(() => {
    fetch("/api/v1/tokens")
      .then((r) => (r.ok ? r.json() : []))
      .then((list) => setTokens(Array.isArray(list) ? list : []))
      .catch(() => toast.error("Could not load your API tokens", ERROR_TOAST));
  }, []);

  async function create(e: FormEvent) {
    e.preventDefault();
    const r = await fetch("/api/v1/tokens", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
    const body = await r.json().catch(() => null);
    if (!r.ok) {
      toast.error(typeof body?.detail === "string" ? body.detail : "Could not create that token", ERROR_TOAST);
      return;
    }
    const { token, ...row } = body;
    setSecret(token);
    setTokens((cur) => [...cur, row]);
    setName("");
    toast.success(`Created the token ${row.name}`);
  }

  async function revoke(t: Token) {
    const r = await fetch(`/api/v1/tokens/${t.id}`, { method: "DELETE" });
    if (r.ok) {
      setTokens((cur) => cur.filter((x) => x.id !== t.id));
      toast.success(`Revoked the token ${t.name}`);
    } else toast.error("Could not revoke that token", ERROR_TOAST);
  }

  return (
    <Card>
      <h3 className="mb-2 text-base font-bold">API tokens for agents (MCP)</h3>
      <p className="mb-2 text-sm text-ink-soft">
        Connect Claude or another agent to Scout. Add an MCP server of type &quot;Streamable HTTP&quot; with this
        URL and the header <code>Authorization: Bearer &lt;token&gt;</code>. The agent can read your Accounts and
        Signals as you; it can never approve drafts or mark anyone contacted.
      </p>
      <p className="mb-3 text-sm">
        <code>{url}</code>
      </p>
      {secret && (
        <div className="mb-3 rounded border border-line p-3 text-sm">
          <p className="mb-1 font-bold">Copy this token now. It will not be shown again.</p>
          <code className="break-all">{secret}</code>
          <div className="mt-2">
            <Button variant="outline" onClick={() => setSecret(null)}>
              Done, I have copied it
            </Button>
          </div>
        </div>
      )}
      <ul className="mb-3 text-sm">
        {tokens.map((t) => (
          <li key={t.id} className="flex items-center justify-between py-1">
            <span>
              <span className="font-bold">{t.name}</span> <code>{t.prefix}…</code>{" "}
              <span className="text-ink-soft">
                created {day(t.created_at)}, {t.last_used_at ? `last used ${day(t.last_used_at)}` : "never used"}
              </span>
            </span>
            <Button variant="ghost" className="h-8" onClick={() => revoke(t)}>
              Revoke {t.name}
            </Button>
          </li>
        ))}
      </ul>
      <form onSubmit={create} className="flex items-end gap-3">
        <Field label="Token name" className="flex-1">
          <Input value={name} placeholder="Claude Desktop" onChange={(e) => setName(e.target.value)} />
        </Field>
        <Button type="submit" disabled={!name.trim()}>
          Create token
        </Button>
      </form>
    </Card>
  );
}
