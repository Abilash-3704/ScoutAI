"""Scout's MCP server: Streamable HTTP on the API process, authenticated by a personal API token.

Tools call `UserServices` in-process (never the REST API). Only read-only tools exist: nothing
here can approve a Draft, mark an Account contacted or sync to a CRM, so Approval stays in the app.
The bearer token is checked by `BearerAuth` before MCP sees the request; the authenticated user's
services travel to the tool through a context variable (the server runs stateless, so every
request is handled in the context that set it)."""

import json
from contextvars import ContextVar
from typing import Annotated

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import Field
from starlette.responses import JSONResponse

from scout.services import ServiceError, UserServices
from scout.tokens import user_for_token

MCP_PATH = "/api/v1/mcp"
_services: ContextVar[UserServices] = ContextVar("scout_mcp_services")

INSTRUCTIONS = (
    "Scout researches companies for sales outreach. Every Fact and Signal carries a source URL and "
    "an exact evidence quote. Start with search_accounts to find companies, then get_account or "
    "list_signals for detail. These tools are read-only; approving and sending happen in the Scout app."
)


def _json(value) -> str:
    return json.dumps(value, default=str)


def build_mcp_server() -> MCPServer:
    mcp = MCPServer("Scout", instructions=INSTRUCTIONS)

    @mcp.tool()
    async def search_accounts(
        query: Annotated[
            str | None, Field(description="Text to look for in the company name or domain, e.g. 'payroll' or 'acme.com'.")
        ] = None,
        status: Annotated[
            str | None,
            Field(description="Only Accounts in this status: new, reviewing, approved, contacted or dismissed."),
        ] = None,
        search_id: Annotated[
            int | None, Field(description="Only companies found by this Search (its id, as shown in the Scout app).")
        ] = None,
        limit: Annotated[int, Field(description="Maximum number of results, 1 to 100.")] = 20,
    ) -> str:
        """Find the user's Accounts (companies Scout has researched or found for them), best match
        first. Returns each company's company_id, domain, name, status and fit/timing/overall scores
        with a plain-language explanation. Call this first to get a company_id or domain for
        get_account and list_signals. Only shows the token owner's own companies."""
        try:
            return _json(await _services.get().search_accounts(query, status, search_id, limit))
        except ServiceError as e:
            raise ToolError(str(e)) from None

    @mcp.tool()
    async def get_account(
        company: Annotated[
            str, Field(description="A company_id (e.g. '12') or domain (e.g. 'acme.com') from search_accounts.")
        ],
    ) -> str:
        """Get everything Scout knows about one Account: status and notes, verified Facts, Signals,
        open roles, tech stack, suggested contact roles and the latest match score with its
        explanation. Every Fact and Signal includes its source_url and the exact evidence quote, so
        claims can be cited. Read-only; it never changes the Account."""
        try:
            return _json(await _services.get().get_account(company))
        except ServiceError as e:
            raise ToolError(str(e)) from None

    @mcp.tool()
    async def list_signals(
        company: Annotated[
            str | None,
            Field(description="A company_id or domain to list one company's Signals; omit to list across all the user's Accounts."),
        ] = None,
        signal_type: Annotated[
            str | None,
            Field(description="Only this type: funding, hiring, launch, leadership_change, expansion, partnership, tech_change or award_event."),
        ] = None,
        limit: Annotated[int, Field(description="Maximum number of Signals, 1 to 100.")] = 50,
    ) -> str:
        """List buying-timing Signals (funding, hiring, launches and similar events), newest first.
        Each has a date, summary, strength, recency (recent or stale), source_url and the exact
        evidence quote. Only verified Signals are returned. Use it to find which accounts have
        something new to talk about."""
        try:
            return _json(await _services.get().list_signals(company, signal_type, limit))
        except ServiceError as e:
            raise ToolError(str(e)) from None

    return mcp


class BearerAuth:
    """ASGI wrapper: 401 unless the request carries a live personal API token."""

    def __init__(self, inner, fastapi_app):
        self.inner = inner
        self.app = fastapi_app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.inner(scope, receive, send)
        header = dict(scope["headers"]).get(b"authorization", b"").decode()
        scheme, _, token = header.partition(" ")
        user = None
        if scheme.lower() == "bearer" and token.strip():
            state = self.app.state
            async with state.db() as db:
                user = await user_for_token(db, token.strip(), state.deps.clock.now())
        if user is None:
            response = JSONResponse(
                {"detail": "Missing or invalid API token. Create one in Scout under Settings."},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
            return await response(scope, receive, send)
        state = self.app.state
        reset = _services.set(UserServices(state.db, state.settings, state.deps.clock, user))
        try:
            await self.inner(scope, receive, send)
        finally:
            _services.reset(reset)


def mount_mcp(fastapi_app) -> MCPServer:
    """Serve MCP at MCP_PATH on `fastapi_app`; returns the server so the app lifespan can run it."""
    server = build_mcp_server()
    inner = server.streamable_http_app(
        streamable_http_path=MCP_PATH,
        stateless_http=True,
        json_response=True,
        # The bearer token is the access control; Host-header allow-listing would only break
        # deployments behind a proxy or custom hostname.
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    fastapi_app.add_route(MCP_PATH, BearerAuth(inner, fastapi_app), methods=["GET", "POST", "DELETE"])
    return server
