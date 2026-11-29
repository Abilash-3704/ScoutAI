"""The real GitHub adapter: the public REST API (an optional token only raises the rate limit)."""

import httpx

from scout.ports import GitHubOrg, GitHubRepo

API = "https://api.github.com"


class HttpGitHub:
    def __init__(self, client: httpx.AsyncClient, token: str | None = None) -> None:
        self._client = client
        self._headers = {"Accept": "application/vnd.github+json"}
        if token:
            self._headers["Authorization"] = f"Bearer {token}"

    async def organization(self, slug: str) -> GitHubOrg | None:
        org = await self._client.get(f"{API}/orgs/{slug}", headers=self._headers)
        if org.status_code != 200:
            return None
        repos = await self._client.get(
            f"{API}/orgs/{slug}/repos",
            params={"per_page": 100, "sort": "pushed", "type": "public"},
            headers=self._headers,
        )
        data = org.json()
        return GitHubOrg(
            login=data.get("login") or slug,
            url=data.get("html_url") or f"https://github.com/{slug}",
            homepage=data.get("blog") or None,
            repos=[
                GitHubRepo(r["name"], r.get("language"), r.get("html_url") or "")
                for r in (repos.json() if repos.status_code == 200 else [])
                if r.get("name") and not r.get("fork")
            ],
            raw=repos.text if repos.status_code == 200 else "",
        )
