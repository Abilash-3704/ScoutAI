"""The real job board and GitHub adapters, against canned API responses (no network)."""

import httpx

from scout.github import HttpGitHub
from scout.jobboards import HttpJobBoard


def client_for(routes: dict[str, object]) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        body = routes.get(str(request.url.copy_with(query=None)))
        return httpx.Response(404) if body is None else httpx.Response(200, json=body)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_greenhouse_roles_are_read_from_the_public_board_api():
    board = HttpJobBoard(
        client_for(
            {
                "https://boards-api.greenhouse.io/v1/boards/acme/jobs": {
                    "jobs": [
                        {
                            "title": "Backend Engineer",
                            "location": {"name": "Berlin"},
                            "absolute_url": "https://boards.greenhouse.io/acme/jobs/1",
                        }
                    ]
                }
            }
        )
    )

    listing = await board.open_roles("acme")

    assert listing.board == "Greenhouse"
    assert listing.url == "https://boards.greenhouse.io/acme"
    assert [(r.title, r.location, r.url) for r in listing.roles] == [
        ("Backend Engineer", "Berlin", "https://boards.greenhouse.io/acme/jobs/1")
    ]


async def test_lever_is_tried_when_greenhouse_has_no_board():
    board = HttpJobBoard(
        client_for(
            {
                "https://api.lever.co/v0/postings/acme": [
                    {
                        "text": "Designer",
                        "categories": {"location": "Remote"},
                        "hostedUrl": "https://jobs.lever.co/acme/1",
                    }
                ]
            }
        )
    )

    listing = await board.open_roles("acme")

    assert listing.board == "Lever"
    assert listing.url == "https://jobs.lever.co/acme"
    assert listing.roles[0].title == "Designer"
    assert listing.roles[0].location == "Remote"


async def test_ashby_roles_are_read_from_the_posting_api():
    board = HttpJobBoard(
        client_for(
            {
                "https://api.ashbyhq.com/posting-api/job-board/acme": {
                    "jobs": [
                        {"title": "Sales Lead", "location": "NYC", "jobUrl": "https://jobs.ashbyhq.com/acme/1"}
                    ]
                }
            }
        )
    )

    listing = await board.open_roles("acme")

    assert listing.board == "Ashby"
    assert listing.roles[0].url == "https://jobs.ashbyhq.com/acme/1"


async def test_no_board_anywhere_means_no_listing():
    assert await HttpJobBoard(client_for({})).open_roles("acme") is None


async def test_github_organization_with_website_and_repo_languages():
    github = HttpGitHub(
        client_for(
            {
                "https://api.github.com/orgs/acme": {
                    "login": "acme",
                    "html_url": "https://github.com/acme",
                    "blog": "https://acme.com",
                },
                "https://api.github.com/orgs/acme/repos": [
                    {"name": "api", "language": "Go", "html_url": "https://github.com/acme/api"}
                ],
            }
        )
    )

    org = await github.organization("acme")

    assert org.url == "https://github.com/acme"
    assert org.homepage == "https://acme.com"
    assert [(r.name, r.language) for r in org.repos] == [("api", "Go")]


async def test_unknown_github_organization_is_none():
    assert await HttpGitHub(client_for({})).organization("acme") is None
