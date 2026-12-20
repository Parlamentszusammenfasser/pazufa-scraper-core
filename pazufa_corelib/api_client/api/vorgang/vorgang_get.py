import datetime
from http import HTTPStatus
from typing import Any, cast

import httpx

from ... import errors
from ...client import AuthenticatedClient, Client
from ...models.list_order import ListOrder
from ...models.parlament import Parlament
from ...models.ressort import Ressort
from ...models.sachgebiet import Sachgebiet
from ...models.vorgang_get_response_200_item import VorgangGetResponse200Item
from ...models.vorgangstyp import Vorgangstyp
from ...types import UNSET, Response, Unset


def _get_kwargs(
    *,
    since: datetime.datetime | Unset = UNSET,
    until: datetime.datetime | Unset = UNSET,
    sg: Sachgebiet | Unset = UNSET,
    rt: Ressort | Unset = UNSET,
    p: Parlament | Unset = UNSET,
    wp: int | Unset = UNSET,
    person: str | Unset = UNSET,
    fach: str | Unset = UNSET,
    org: str | Unset = UNSET,
    vgtyp: Vorgangstyp | Unset = UNSET,
    page: int | Unset = UNSET,
    per_page: int | Unset = UNSET,
    order: ListOrder | Unset = UNSET,
    expand: bool | Unset = UNSET,
    if_modified_since: None | str | Unset = UNSET,
    if_none_match: str | Unset = UNSET,
) -> dict[str, Any]:
    headers: dict[str, Any] = {}
    if not isinstance(if_modified_since, Unset):
        headers["if-modified-since"] = if_modified_since

    if not isinstance(if_none_match, Unset):
        headers["if-none-match"] = if_none_match

    params: dict[str, Any] = {}

    json_since: str | Unset = UNSET
    if not isinstance(since, Unset):
        json_since = since.isoformat()
    params["since"] = json_since

    json_until: str | Unset = UNSET
    if not isinstance(until, Unset):
        json_until = until.isoformat()
    params["until"] = json_until

    json_sg: int | Unset = UNSET
    if not isinstance(sg, Unset):
        json_sg = sg.value

    params["sg"] = json_sg

    json_rt: str | Unset = UNSET
    if not isinstance(rt, Unset):
        json_rt = rt.value

    params["rt"] = json_rt

    json_p: str | Unset = UNSET
    if not isinstance(p, Unset):
        json_p = p.value

    params["p"] = json_p

    params["wp"] = wp

    params["person"] = person

    params["fach"] = fach

    params["org"] = org

    json_vgtyp: str | Unset = UNSET
    if not isinstance(vgtyp, Unset):
        json_vgtyp = vgtyp.value

    params["vgtyp"] = json_vgtyp

    params["page"] = page

    params["per_page"] = per_page

    json_order: str | Unset = UNSET
    if not isinstance(order, Unset):
        json_order = order.value

    params["order"] = json_order

    params["expand"] = expand

    params = {k: v for k, v in params.items() if v is not UNSET and v is not None}

    _kwargs: dict[str, Any] = {
        "method": "get",
        "url": "/api/v2/vorgang",
        "params": params,
    }

    _kwargs["headers"] = headers
    return _kwargs


def _parse_response(
    *, client: AuthenticatedClient | Client, response: httpx.Response
) -> Any | list[VorgangGetResponse200Item] | str | None:
    if response.status_code == 200:
        response_200 = []
        _response_200 = response.json()
        for response_200_item_data in _response_200:
            response_200_item = VorgangGetResponse200Item.from_dict(response_200_item_data)

            response_200.append(response_200_item)

        return response_200

    if response.status_code == 204:
        response_204 = cast(Any, None)
        return response_204

    if response.status_code == 304:
        response_304 = cast(Any, None)
        return response_304

    if response.status_code == 400:
        response_400 = cast(Any, None)
        return response_400

    if response.status_code == 500:
        response_500 = response.text
        return response_500

    if client.raise_on_unexpected_status:
        raise errors.UnexpectedStatus(response.status_code, response.content)
    else:
        return None


def _build_response(
    *, client: AuthenticatedClient | Client, response: httpx.Response
) -> Response[Any | list[VorgangGetResponse200Item] | str]:
    return Response(
        status_code=HTTPStatus(response.status_code),
        content=response.content,
        headers=response.headers,
        parsed=_parse_response(client=client, response=response),
    )


def sync_detailed(
    *,
    client: AuthenticatedClient | Client,
    since: datetime.datetime | Unset = UNSET,
    until: datetime.datetime | Unset = UNSET,
    sg: Sachgebiet | Unset = UNSET,
    rt: Ressort | Unset = UNSET,
    p: Parlament | Unset = UNSET,
    wp: int | Unset = UNSET,
    person: str | Unset = UNSET,
    fach: str | Unset = UNSET,
    org: str | Unset = UNSET,
    vgtyp: Vorgangstyp | Unset = UNSET,
    page: int | Unset = UNSET,
    per_page: int | Unset = UNSET,
    order: ListOrder | Unset = UNSET,
    expand: bool | Unset = UNSET,
    if_modified_since: None | str | Unset = UNSET,
    if_none_match: str | Unset = UNSET,
) -> Response[Any | list[VorgangGetResponse200Item] | str]:
    """Retrieves a filterable list of legislative processes. Returns up to 64 processes per request, which
    can be filtered by various criteria including time range, parliament, and electoral period.

    Args:
        since (datetime.datetime | Unset):
        until (datetime.datetime | Unset):
        sg (Sachgebiet | Unset): Sachgebiet / Themenbereich inspired by the  Parlamentsspiegel.
            Within the Parlamentsspiegel search this corresponds to the parameter `fqVSys`
        rt (Ressort | Unset): Ressort, which the Vorgang is associated with. Usually the name of a
            ministry
        p (Parlament | Unset): Enumeration of parliaments or similar bodies in germany. The naming
            adheres to ISO 3166-2:DE
        wp (int | Unset):
        person (str | Unset):
        fach (str | Unset):
        org (str | Unset):
        vgtyp (Vorgangstyp | Unset): The legislative Track we are on. Together with a parliament,
            this tells us about the possible stations that can occurr within
        page (int | Unset):
        per_page (int | Unset):
        order (ListOrder | Unset):
        expand (bool | Unset):
        if_modified_since (None | str | Unset):
        if_none_match (str | Unset):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[Any | list[VorgangGetResponse200Item] | str]
    """

    kwargs = _get_kwargs(
        since=since,
        until=until,
        sg=sg,
        rt=rt,
        p=p,
        wp=wp,
        person=person,
        fach=fach,
        org=org,
        vgtyp=vgtyp,
        page=page,
        per_page=per_page,
        order=order,
        expand=expand,
        if_modified_since=if_modified_since,
        if_none_match=if_none_match,
    )

    response = client.get_httpx_client().request(
        **kwargs,
    )

    return _build_response(client=client, response=response)


def sync(
    *,
    client: AuthenticatedClient | Client,
    since: datetime.datetime | Unset = UNSET,
    until: datetime.datetime | Unset = UNSET,
    sg: Sachgebiet | Unset = UNSET,
    rt: Ressort | Unset = UNSET,
    p: Parlament | Unset = UNSET,
    wp: int | Unset = UNSET,
    person: str | Unset = UNSET,
    fach: str | Unset = UNSET,
    org: str | Unset = UNSET,
    vgtyp: Vorgangstyp | Unset = UNSET,
    page: int | Unset = UNSET,
    per_page: int | Unset = UNSET,
    order: ListOrder | Unset = UNSET,
    expand: bool | Unset = UNSET,
    if_modified_since: None | str | Unset = UNSET,
    if_none_match: str | Unset = UNSET,
) -> Any | list[VorgangGetResponse200Item] | str | None:
    """Retrieves a filterable list of legislative processes. Returns up to 64 processes per request, which
    can be filtered by various criteria including time range, parliament, and electoral period.

    Args:
        since (datetime.datetime | Unset):
        until (datetime.datetime | Unset):
        sg (Sachgebiet | Unset): Sachgebiet / Themenbereich inspired by the  Parlamentsspiegel.
            Within the Parlamentsspiegel search this corresponds to the parameter `fqVSys`
        rt (Ressort | Unset): Ressort, which the Vorgang is associated with. Usually the name of a
            ministry
        p (Parlament | Unset): Enumeration of parliaments or similar bodies in germany. The naming
            adheres to ISO 3166-2:DE
        wp (int | Unset):
        person (str | Unset):
        fach (str | Unset):
        org (str | Unset):
        vgtyp (Vorgangstyp | Unset): The legislative Track we are on. Together with a parliament,
            this tells us about the possible stations that can occurr within
        page (int | Unset):
        per_page (int | Unset):
        order (ListOrder | Unset):
        expand (bool | Unset):
        if_modified_since (None | str | Unset):
        if_none_match (str | Unset):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Any | list[VorgangGetResponse200Item] | str
    """

    return sync_detailed(
        client=client,
        since=since,
        until=until,
        sg=sg,
        rt=rt,
        p=p,
        wp=wp,
        person=person,
        fach=fach,
        org=org,
        vgtyp=vgtyp,
        page=page,
        per_page=per_page,
        order=order,
        expand=expand,
        if_modified_since=if_modified_since,
        if_none_match=if_none_match,
    ).parsed


async def asyncio_detailed(
    *,
    client: AuthenticatedClient | Client,
    since: datetime.datetime | Unset = UNSET,
    until: datetime.datetime | Unset = UNSET,
    sg: Sachgebiet | Unset = UNSET,
    rt: Ressort | Unset = UNSET,
    p: Parlament | Unset = UNSET,
    wp: int | Unset = UNSET,
    person: str | Unset = UNSET,
    fach: str | Unset = UNSET,
    org: str | Unset = UNSET,
    vgtyp: Vorgangstyp | Unset = UNSET,
    page: int | Unset = UNSET,
    per_page: int | Unset = UNSET,
    order: ListOrder | Unset = UNSET,
    expand: bool | Unset = UNSET,
    if_modified_since: None | str | Unset = UNSET,
    if_none_match: str | Unset = UNSET,
) -> Response[Any | list[VorgangGetResponse200Item] | str]:
    """Retrieves a filterable list of legislative processes. Returns up to 64 processes per request, which
    can be filtered by various criteria including time range, parliament, and electoral period.

    Args:
        since (datetime.datetime | Unset):
        until (datetime.datetime | Unset):
        sg (Sachgebiet | Unset): Sachgebiet / Themenbereich inspired by the  Parlamentsspiegel.
            Within the Parlamentsspiegel search this corresponds to the parameter `fqVSys`
        rt (Ressort | Unset): Ressort, which the Vorgang is associated with. Usually the name of a
            ministry
        p (Parlament | Unset): Enumeration of parliaments or similar bodies in germany. The naming
            adheres to ISO 3166-2:DE
        wp (int | Unset):
        person (str | Unset):
        fach (str | Unset):
        org (str | Unset):
        vgtyp (Vorgangstyp | Unset): The legislative Track we are on. Together with a parliament,
            this tells us about the possible stations that can occurr within
        page (int | Unset):
        per_page (int | Unset):
        order (ListOrder | Unset):
        expand (bool | Unset):
        if_modified_since (None | str | Unset):
        if_none_match (str | Unset):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[Any | list[VorgangGetResponse200Item] | str]
    """

    kwargs = _get_kwargs(
        since=since,
        until=until,
        sg=sg,
        rt=rt,
        p=p,
        wp=wp,
        person=person,
        fach=fach,
        org=org,
        vgtyp=vgtyp,
        page=page,
        per_page=per_page,
        order=order,
        expand=expand,
        if_modified_since=if_modified_since,
        if_none_match=if_none_match,
    )

    response = await client.get_async_httpx_client().request(**kwargs)

    return _build_response(client=client, response=response)


async def asyncio(
    *,
    client: AuthenticatedClient | Client,
    since: datetime.datetime | Unset = UNSET,
    until: datetime.datetime | Unset = UNSET,
    sg: Sachgebiet | Unset = UNSET,
    rt: Ressort | Unset = UNSET,
    p: Parlament | Unset = UNSET,
    wp: int | Unset = UNSET,
    person: str | Unset = UNSET,
    fach: str | Unset = UNSET,
    org: str | Unset = UNSET,
    vgtyp: Vorgangstyp | Unset = UNSET,
    page: int | Unset = UNSET,
    per_page: int | Unset = UNSET,
    order: ListOrder | Unset = UNSET,
    expand: bool | Unset = UNSET,
    if_modified_since: None | str | Unset = UNSET,
    if_none_match: str | Unset = UNSET,
) -> Any | list[VorgangGetResponse200Item] | str | None:
    """Retrieves a filterable list of legislative processes. Returns up to 64 processes per request, which
    can be filtered by various criteria including time range, parliament, and electoral period.

    Args:
        since (datetime.datetime | Unset):
        until (datetime.datetime | Unset):
        sg (Sachgebiet | Unset): Sachgebiet / Themenbereich inspired by the  Parlamentsspiegel.
            Within the Parlamentsspiegel search this corresponds to the parameter `fqVSys`
        rt (Ressort | Unset): Ressort, which the Vorgang is associated with. Usually the name of a
            ministry
        p (Parlament | Unset): Enumeration of parliaments or similar bodies in germany. The naming
            adheres to ISO 3166-2:DE
        wp (int | Unset):
        person (str | Unset):
        fach (str | Unset):
        org (str | Unset):
        vgtyp (Vorgangstyp | Unset): The legislative Track we are on. Together with a parliament,
            this tells us about the possible stations that can occurr within
        page (int | Unset):
        per_page (int | Unset):
        order (ListOrder | Unset):
        expand (bool | Unset):
        if_modified_since (None | str | Unset):
        if_none_match (str | Unset):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Any | list[VorgangGetResponse200Item] | str
    """

    return (
        await asyncio_detailed(
            client=client,
            since=since,
            until=until,
            sg=sg,
            rt=rt,
            p=p,
            wp=wp,
            person=person,
            fach=fach,
            org=org,
            vgtyp=vgtyp,
            page=page,
            per_page=per_page,
            order=order,
            expand=expand,
            if_modified_since=if_modified_since,
            if_none_match=if_none_match,
        )
    ).parsed
