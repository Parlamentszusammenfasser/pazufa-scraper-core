import datetime
from http import HTTPStatus
from typing import Any, cast
from urllib.parse import quote

import httpx

from ... import errors
from ...client import AuthenticatedClient, Client
from ...models.kal_date_get_response_200_item import KalDateGetResponse200Item
from ...models.list_order import ListOrder
from ...models.parlament import Parlament
from ...types import UNSET, Response, Unset


def _get_kwargs(
    parlament: Parlament,
    datum: datetime.date,
    *,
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
        "url": "/api/v2/kalender/{parlament}/{datum}".format(
            parlament=quote(str(parlament), safe=""),
            datum=quote(str(datum), safe=""),
        ),
        "params": params,
    }

    _kwargs["headers"] = headers
    return _kwargs


def _parse_response(
    *, client: AuthenticatedClient | Client, response: httpx.Response
) -> Any | list[KalDateGetResponse200Item] | str | None:
    if response.status_code == 200:
        response_200 = []
        _response_200 = response.json()
        for response_200_item_data in _response_200:
            response_200_item = KalDateGetResponse200Item.from_dict(response_200_item_data)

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
) -> Response[Any | list[KalDateGetResponse200Item] | str]:
    return Response(
        status_code=HTTPStatus(response.status_code),
        content=response.content,
        headers=response.headers,
        parsed=_parse_response(client=client, response=response),
    )


def sync_detailed(
    parlament: Parlament,
    datum: datetime.date,
    *,
    client: AuthenticatedClient | Client,
    page: int | Unset = UNSET,
    per_page: int | Unset = UNSET,
    order: ListOrder | Unset = UNSET,
    expand: bool | Unset = UNSET,
    if_modified_since: None | str | Unset = UNSET,
    if_none_match: str | Unset = UNSET,
) -> Response[Any | list[KalDateGetResponse200Item] | str]:
    """Retrieves a list of parliamentary sessions for a specific date and parliament. Provides all sessions
    scheduled for the given day in the specified parliamentary body.

    Args:
        parlament (Parlament): Enumeration of parliaments or similar bodies in germany. The naming
            adheres to ISO 3166-2:DE
        datum (datetime.date):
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
        Response[Any | list[KalDateGetResponse200Item] | str]
    """

    kwargs = _get_kwargs(
        parlament=parlament,
        datum=datum,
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
    parlament: Parlament,
    datum: datetime.date,
    *,
    client: AuthenticatedClient | Client,
    page: int | Unset = UNSET,
    per_page: int | Unset = UNSET,
    order: ListOrder | Unset = UNSET,
    expand: bool | Unset = UNSET,
    if_modified_since: None | str | Unset = UNSET,
    if_none_match: str | Unset = UNSET,
) -> Any | list[KalDateGetResponse200Item] | str | None:
    """Retrieves a list of parliamentary sessions for a specific date and parliament. Provides all sessions
    scheduled for the given day in the specified parliamentary body.

    Args:
        parlament (Parlament): Enumeration of parliaments or similar bodies in germany. The naming
            adheres to ISO 3166-2:DE
        datum (datetime.date):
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
        Any | list[KalDateGetResponse200Item] | str
    """

    return sync_detailed(
        parlament=parlament,
        datum=datum,
        client=client,
        page=page,
        per_page=per_page,
        order=order,
        expand=expand,
        if_modified_since=if_modified_since,
        if_none_match=if_none_match,
    ).parsed


async def asyncio_detailed(
    parlament: Parlament,
    datum: datetime.date,
    *,
    client: AuthenticatedClient | Client,
    page: int | Unset = UNSET,
    per_page: int | Unset = UNSET,
    order: ListOrder | Unset = UNSET,
    expand: bool | Unset = UNSET,
    if_modified_since: None | str | Unset = UNSET,
    if_none_match: str | Unset = UNSET,
) -> Response[Any | list[KalDateGetResponse200Item] | str]:
    """Retrieves a list of parliamentary sessions for a specific date and parliament. Provides all sessions
    scheduled for the given day in the specified parliamentary body.

    Args:
        parlament (Parlament): Enumeration of parliaments or similar bodies in germany. The naming
            adheres to ISO 3166-2:DE
        datum (datetime.date):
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
        Response[Any | list[KalDateGetResponse200Item] | str]
    """

    kwargs = _get_kwargs(
        parlament=parlament,
        datum=datum,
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
    parlament: Parlament,
    datum: datetime.date,
    *,
    client: AuthenticatedClient | Client,
    page: int | Unset = UNSET,
    per_page: int | Unset = UNSET,
    order: ListOrder | Unset = UNSET,
    expand: bool | Unset = UNSET,
    if_modified_since: None | str | Unset = UNSET,
    if_none_match: str | Unset = UNSET,
) -> Any | list[KalDateGetResponse200Item] | str | None:
    """Retrieves a list of parliamentary sessions for a specific date and parliament. Provides all sessions
    scheduled for the given day in the specified parliamentary body.

    Args:
        parlament (Parlament): Enumeration of parliaments or similar bodies in germany. The naming
            adheres to ISO 3166-2:DE
        datum (datetime.date):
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
        Any | list[KalDateGetResponse200Item] | str
    """

    return (
        await asyncio_detailed(
            parlament=parlament,
            datum=datum,
            client=client,
            page=page,
            per_page=per_page,
            order=order,
            expand=expand,
            if_modified_since=if_modified_since,
            if_none_match=if_none_match,
        )
    ).parsed
