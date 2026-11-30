"""Watchlists: named lists of Companies a user monitors.
Seam: the REST API with fakes at the ports."""

from test_accounts import make_company, switch_to_new_user
from test_auth import signup

URL = "/api/v1/watchlists"


async def new_list(client, name="Priority"):
    response = await client.post(URL, json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()


async def test_watchlists_need_login(client):
    assert (await client.get(URL)).status_code == 401
    assert (await client.post(URL, json={"name": "x"})).status_code == 401


async def test_create_list_rename_and_delete_a_watchlist(client):
    await signup(client)
    created = await new_list(client, "Priority")
    assert created["name"] == "Priority" and created["items"] == []

    assert [w["name"] for w in (await client.get(URL)).json()] == ["Priority"]

    renamed = await client.patch(f"{URL}/{created['id']}", json={"name": "Hot"})
    assert renamed.json()["name"] == "Hot"

    assert (await client.delete(f"{URL}/{created['id']}")).status_code == 204
    assert (await client.get(URL)).json() == []
    assert (await client.delete(f"{URL}/{created['id']}")).status_code == 404


async def test_a_blank_or_duplicate_name_is_rejected(client):
    await signup(client)
    await new_list(client, "Priority")
    assert (await client.post(URL, json={"name": "  "})).status_code == 422
    assert (await client.post(URL, json={"name": "Priority"})).status_code == 409


async def test_companies_are_added_listed_and_removed(client, fakes):
    await signup(client)
    company_id, domain = await make_company(client, fakes)
    watchlist = await new_list(client)

    added = await client.post(f"{URL}/{watchlist['id']}/items", json={"company_id": company_id})
    assert added.status_code == 201
    again = await client.post(f"{URL}/{watchlist['id']}/items", json={"company_id": company_id})
    assert again.status_code == 200  # already there: nothing changes

    items = (await client.get(URL)).json()[0]["items"]
    assert [(i["company_id"], i["domain"]) for i in items] == [(company_id, domain)]

    assert (await client.delete(f"{URL}/{watchlist['id']}/items/{company_id}")).status_code == 204
    assert (await client.get(URL)).json()[0]["items"] == []
    assert (await client.delete(f"{URL}/{watchlist['id']}/items/{company_id}")).status_code == 404


async def test_a_company_can_be_added_by_domain_and_unknown_ones_are_refused(client, fakes):
    await signup(client)
    _, domain = await make_company(client, fakes)
    watchlist = await new_list(client)
    items = f"{URL}/{watchlist['id']}/items"

    assert (await client.post(items, json={"domain": f"https://www.{domain}/"})).status_code == 201
    assert (await client.post(items, json={"domain": "nope.example"})).status_code == 404
    assert (await client.post(items, json={"company_id": 999999})).status_code == 404
    assert (await client.post(items, json={})).status_code == 422


async def test_watchlists_belong_to_their_user(client, fakes):
    await signup(client)
    company_id, _ = await make_company(client, fakes)
    watchlist = await new_list(client)
    await client.post(f"{URL}/{watchlist['id']}/items", json={"company_id": company_id})

    await switch_to_new_user(client)

    assert (await client.get(URL)).json() == []
    assert (await client.patch(f"{URL}/{watchlist['id']}", json={"name": "x"})).status_code == 404
    added = await client.post(f"{URL}/{watchlist['id']}/items", json={"company_id": company_id})
    assert added.status_code == 404
    assert (await client.delete(f"{URL}/{watchlist['id']}")).status_code == 404
    await new_list(client, "Priority")  # the same name is fine for another user


async def test_a_company_the_user_never_met_cannot_be_watched_by_id_or_domain(client, fakes):
    await signup(client)
    company_id, domain = await make_company(client, fakes)  # researched by the first user
    await switch_to_new_user(client)
    watchlist = await new_list(client)
    items = f"{URL}/{watchlist['id']}/items"

    assert (await client.post(items, json={"company_id": company_id})).status_code == 404
    assert (await client.post(items, json={"domain": domain})).status_code == 404

    researched = await client.post("/api/v1/companies", json={"domain": domain})  # now they have
    assert researched.status_code in (200, 201)
    assert (await client.post(items, json={"domain": domain})).status_code == 201
