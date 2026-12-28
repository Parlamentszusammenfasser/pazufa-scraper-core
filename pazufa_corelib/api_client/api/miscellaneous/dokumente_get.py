import datetime
from http import HTTPStatus
from typing import Any, cast

import httpx

from ... import errors
from ...client import AuthenticatedClient, Client
from ...models.dokument_format import DokumentFormat
from ...models.dokumente_get_response_200_type_0_item import (
    DokumenteGetResponse200Type0Item,
)
from ...models.dokumente_get_response_200_type_1_item import (
    DokumenteGetResponse200Type1Item,
)
from ...models.list_order import ListOrder
from ...types import UNSET, Response, Unset


def _get_kwargs(
    *,
    since: datetime.datetime | Unset = UNSET,
    until: datetime.datetime | Unset = UNSET,
    page: int | Unset = UNSET,
    per_page: int | Unset = UNSET,
    order: ListOrder | Unset = UNSET,
    format_: DokumentFormat | Unset = UNSET,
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

    params["page"] = page

    params["per_page"] = per_page

    json_order: str | Unset = UNSET
    if not isinstance(order, Unset):
        json_order = order.value

    params["order"] = json_order

    json_format_: str | Unset = UNSET
    if not isinstance(format_, Unset):
        json_format_ = format_.value

    params["format"] = json_format_

    params = {k: v for k, v in params.items() if v is not UNSET and v is not None}

    _kwargs: dict[str, Any] = {
        "method": "get",
        "url": "/api/v2/dokument",
        "params": params,
    }

    _kwargs["headers"] = headers
    return _kwargs


def _parse_response(
    *, client: AuthenticatedClient | Client, response: httpx.Response
) -> Any | list[DokumenteGetResponse200Type0Item] | list[DokumenteGetResponse200Type1Item] | str | None:
    if response.status_code == 200:

        def _parse_response_200(
            data: object,
        ) -> list[DokumenteGetResponse200Type0Item] | list[DokumenteGetResponse200Type1Item]:
            try:
                if not isinstance(data, list):
                    raise TypeError()
                response_200_type_0 = []
                _response_200_type_0 = data
                for response_200_type_0_item_data in _response_200_type_0:
                    response_200_type_0_item = DokumenteGetResponse200Type0Item.from_dict(response_200_type_0_item_data)

                    response_200_type_0.append(response_200_type_0_item)

                return response_200_type_0
            except (TypeError, ValueError, AttributeError, KeyError):
                pass
            if not isinstance(data, list):
                raise TypeError()
            response_200_type_1 = []
            _response_200_type_1 = data
            for response_200_type_1_item_data in _response_200_type_1:
                response_200_type_1_item = DokumenteGetResponse200Type1Item.from_dict(response_200_type_1_item_data)

                response_200_type_1.append(response_200_type_1_item)

            return response_200_type_1

        response_200 = _parse_response_200(response.json())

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
) -> Response[Any | list[DokumenteGetResponse200Type0Item] | list[DokumenteGetResponse200Type1Item] | str]:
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
    page: int | Unset = UNSET,
    per_page: int | Unset = UNSET,
    order: ListOrder | Unset = UNSET,
    format_: DokumentFormat | Unset = UNSET,
    if_modified_since: None | str | Unset = UNSET,
    if_none_match: str | Unset = UNSET,
) -> Response[Any | list[DokumenteGetResponse200Type0Item] | list[DokumenteGetResponse200Type1Item] | str]:
    """Retrieves a Paginated list of documents from the Backend. Ordered by zp_modifiziert

    Args:
        since (datetime.datetime | Unset):
        until (datetime.datetime | Unset):
        page (int | Unset):
        per_page (int | Unset):
        order (ListOrder | Unset):
        format_ (DokumentFormat | Unset): Format of return of the documents. Defaults to pazufa
        if_modified_since (None | str | Unset):
        if_none_match (str | Unset):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[Any | list[DokumenteGetResponse200Type0Item] | list[DokumenteGetResponse200Type1Item] | str]
    """

    kwargs = _get_kwargs(
        since=since,
        until=until,
        page=page,
        per_page=per_page,
        order=order,
        format_=format_,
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
    page: int | Unset = UNSET,
    per_page: int | Unset = UNSET,
    order: ListOrder | Unset = UNSET,
    format_: DokumentFormat | Unset = UNSET,
    if_modified_since: None | str | Unset = UNSET,
    if_none_match: str | Unset = UNSET,
) -> Any | list[DokumenteGetResponse200Type0Item] | list[DokumenteGetResponse200Type1Item] | str | None:
    """Retrieves a Paginated list of documents from the Backend. Ordered by zp_modifiziert

    Args:
        since (datetime.datetime | Unset):
        until (datetime.datetime | Unset):
        page (int | Unset):
        per_page (int | Unset):
        order (ListOrder | Unset):
        format_ (DokumentFormat | Unset): Format of return of the documents. Defaults to pazufa
        if_modified_since (None | str | Unset):
        if_none_match (str | Unset):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Any | list[DokumenteGetResponse200Type0Item] | list[DokumenteGetResponse200Type1Item] | str
    """

    return sync_detailed(
        client=client,
        since=since,
        until=until,
        page=page,
        per_page=per_page,
        order=order,
        format_=format_,
        if_modified_since=if_modified_since,
        if_none_match=if_none_match,
    ).parsed


async def asyncio_detailed(
    *,
    client: AuthenticatedClient | Client,
    since: datetime.datetime | Unset = UNSET,
    until: datetime.datetime | Unset = UNSET,
    page: int | Unset = UNSET,
    per_page: int | Unset = UNSET,
    order: ListOrder | Unset = UNSET,
    format_: DokumentFormat | Unset = UNSET,
    if_modified_since: None | str | Unset = UNSET,
    if_none_match: str | Unset = UNSET,
) -> Response[Any | list[DokumenteGetResponse200Type0Item] | list[DokumenteGetResponse200Type1Item] | str]:
    """Retrieves a Paginated list of documents from the Backend. Ordered by zp_modifiziert

    Args:
        since (datetime.datetime | Unset):
        until (datetime.datetime | Unset):
        page (int | Unset):
        per_page (int | Unset):
        order (ListOrder | Unset):
        format_ (DokumentFormat | Unset): Format of return of the documents. Defaults to pazufa
        if_modified_since (None | str | Unset):
        if_none_match (str | Unset):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[Any | list[DokumenteGetResponse200Type0Item] | list[DokumenteGetResponse200Type1Item] | str]
    """

    kwargs = _get_kwargs(
        since=since,
        until=until,
        page=page,
        per_page=per_page,
        order=order,
        format_=format_,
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
    page: int | Unset = UNSET,
    per_page: int | Unset = UNSET,
    order: ListOrder | Unset = UNSET,
    format_: DokumentFormat | Unset = UNSET,
    if_modified_since: None | str | Unset = UNSET,
    if_none_match: str | Unset = UNSET,
) -> Any | list[DokumenteGetResponse200Type0Item] | list[DokumenteGetResponse200Type1Item] | str | None:
    """Retrieves a Paginated list of documents from the Backend. Ordered by zp_modifiziert

    Args:
        since (datetime.datetime | Unset):
        until (datetime.datetime | Unset):
        page (int | Unset):
        per_page (int | Unset):
        order (ListOrder | Unset):
        format_ (DokumentFormat | Unset): Format of return of the documents. Defaults to pazufa
        if_modified_since (None | str | Unset):
        if_none_match (str | Unset):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Any | list[DokumenteGetResponse200Type0Item] | list[DokumenteGetResponse200Type1Item] | str
    """

    return (
        await asyncio_detailed(
            client=client,
            since=since,
            until=until,
            page=page,
            per_page=per_page,
            order=order,
            format_=format_,
            if_modified_since=if_modified_since,
            if_none_match=if_none_match,
        )
    ).parsed
