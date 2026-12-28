from __future__ import annotations

import datetime
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, TypeVar, cast

from attrs import define as _attrs_define
from attrs import field as _attrs_field

from ..models.mime import Mime
from ..types import UNSET, Unset

if TYPE_CHECKING:
    from ..models.ftm_dokument_pages import FTMDokumentPages


T = TypeVar("T", bound="DokumenteGetResponse200Type1Item")


@_attrs_define
class DokumenteGetResponse200Type1Item:
    """
    Attributes:
        aleph_url (str):
        author (str):
        authored_at (datetime.datetime):
        body_text (str):
        companies_mentioned (list[str]):
        content_hash (str):
        country (str):
        crawler (str):
        created_at (datetime.datetime):
        date (datetime.datetime):
        description (str):
        email_mentioned (list[str]):
        encoding (str):
        file_size (int):
        iban_mentioned (list[str]):
        ip_mentioned (list[str]):
        keywords (list[str]):
        language (str):
        location_mentioned (list[str]):
        mime_type (Mime):
        modified_at (datetime.datetime):
        names_mentioned (list[str]):
        pages (list[FTMDokumentPages]):
        pdf_hash (str):
        people_mentioned (list[str]):
        phone_mentioned (list[str]):
        program (str):
        published_at (datetime.datetime):
        publisher (str):
        publisher_url (str):
        retrieved_at (datetime.datetime):
        source_url (str):
        summary (str):
        topics (list[str]):
        wikidata_id (str):
        extension (None | str | Unset):
        file_name (None | str | Unset):
        generator (None | str | Unset):
        parent (None | str | Unset):
        title (None | str | Unset):
    """

    aleph_url: str
    author: str
    authored_at: datetime.datetime
    body_text: str
    companies_mentioned: list[str]
    content_hash: str
    country: str
    crawler: str
    created_at: datetime.datetime
    date: datetime.datetime
    description: str
    email_mentioned: list[str]
    encoding: str
    file_size: int
    iban_mentioned: list[str]
    ip_mentioned: list[str]
    keywords: list[str]
    language: str
    location_mentioned: list[str]
    mime_type: Mime
    modified_at: datetime.datetime
    names_mentioned: list[str]
    pages: list[FTMDokumentPages]
    pdf_hash: str
    people_mentioned: list[str]
    phone_mentioned: list[str]
    program: str
    published_at: datetime.datetime
    publisher: str
    publisher_url: str
    retrieved_at: datetime.datetime
    source_url: str
    summary: str
    topics: list[str]
    wikidata_id: str
    extension: None | str | Unset = UNSET
    file_name: None | str | Unset = UNSET
    generator: None | str | Unset = UNSET
    parent: None | str | Unset = UNSET
    title: None | str | Unset = UNSET
    additional_properties: dict[str, Any] = _attrs_field(init=False, factory=dict)

    def to_dict(self) -> dict[str, Any]:
        aleph_url = self.aleph_url

        author = self.author

        authored_at = self.authored_at.isoformat()

        body_text = self.body_text

        companies_mentioned = self.companies_mentioned

        content_hash = self.content_hash

        country = self.country

        crawler = self.crawler

        created_at = self.created_at.isoformat()

        date = self.date.isoformat()

        description = self.description

        email_mentioned = self.email_mentioned

        encoding = self.encoding

        file_size = self.file_size

        iban_mentioned = self.iban_mentioned

        ip_mentioned = self.ip_mentioned

        keywords = self.keywords

        language = self.language

        location_mentioned = self.location_mentioned

        mime_type = self.mime_type.value

        modified_at = self.modified_at.isoformat()

        names_mentioned = self.names_mentioned

        pages = []
        for pages_item_data in self.pages:
            pages_item = pages_item_data.to_dict()
            pages.append(pages_item)

        pdf_hash = self.pdf_hash

        people_mentioned = self.people_mentioned

        phone_mentioned = self.phone_mentioned

        program = self.program

        published_at = self.published_at.isoformat()

        publisher = self.publisher

        publisher_url = self.publisher_url

        retrieved_at = self.retrieved_at.isoformat()

        source_url = self.source_url

        summary = self.summary

        topics = self.topics

        wikidata_id = self.wikidata_id

        extension: None | str | Unset
        if isinstance(self.extension, Unset):
            extension = UNSET
        else:
            extension = self.extension

        file_name: None | str | Unset
        if isinstance(self.file_name, Unset):
            file_name = UNSET
        else:
            file_name = self.file_name

        generator: None | str | Unset
        if isinstance(self.generator, Unset):
            generator = UNSET
        else:
            generator = self.generator

        parent: None | str | Unset
        if isinstance(self.parent, Unset):
            parent = UNSET
        else:
            parent = self.parent

        title: None | str | Unset
        if isinstance(self.title, Unset):
            title = UNSET
        else:
            title = self.title

        field_dict: dict[str, Any] = {}
        field_dict.update(self.additional_properties)
        field_dict.update(
            {
                "alephUrl": aleph_url,
                "author": author,
                "authoredAt": authored_at,
                "bodyText": body_text,
                "companiesMentioned": companies_mentioned,
                "contentHash": content_hash,
                "country": country,
                "crawler": crawler,
                "createdAt": created_at,
                "date": date,
                "description": description,
                "emailMentioned": email_mentioned,
                "encoding": encoding,
                "fileSize": file_size,
                "ibanMentioned": iban_mentioned,
                "ipMentioned": ip_mentioned,
                "keywords": keywords,
                "language": language,
                "locationMentioned": location_mentioned,
                "mimeType": mime_type,
                "modifiedAt": modified_at,
                "namesMentioned": names_mentioned,
                "pages": pages,
                "pdfHash": pdf_hash,
                "peopleMentioned": people_mentioned,
                "phoneMentioned": phone_mentioned,
                "program": program,
                "publishedAt": published_at,
                "publisher": publisher,
                "publisherUrl": publisher_url,
                "retrievedAt": retrieved_at,
                "sourceUrl": source_url,
                "summary": summary,
                "topics": topics,
                "wikidataId": wikidata_id,
            }
        )
        if extension is not UNSET:
            field_dict["extension"] = extension
        if file_name is not UNSET:
            field_dict["fileName"] = file_name
        if generator is not UNSET:
            field_dict["generator"] = generator
        if parent is not UNSET:
            field_dict["parent"] = parent
        if title is not UNSET:
            field_dict["title"] = title

        return field_dict

    @classmethod
    def from_dict(cls: type[T], src_dict: Mapping[str, Any]) -> T:
        from ..models.ftm_dokument_pages import FTMDokumentPages  # noqa: PLC0415

        d = dict(src_dict)
        aleph_url = d.pop("alephUrl")

        author = d.pop("author")

        authored_at = datetime.datetime.fromisoformat(d.pop("authoredAt"))

        body_text = d.pop("bodyText")

        companies_mentioned = cast(list[str], d.pop("companiesMentioned"))

        content_hash = d.pop("contentHash")

        country = d.pop("country")

        crawler = d.pop("crawler")

        created_at = datetime.datetime.fromisoformat(d.pop("createdAt"))

        date = datetime.datetime.fromisoformat(d.pop("date"))

        description = d.pop("description")

        email_mentioned = cast(list[str], d.pop("emailMentioned"))

        encoding = d.pop("encoding")

        file_size = d.pop("fileSize")

        iban_mentioned = cast(list[str], d.pop("ibanMentioned"))

        ip_mentioned = cast(list[str], d.pop("ipMentioned"))

        keywords = cast(list[str], d.pop("keywords"))

        language = d.pop("language")

        location_mentioned = cast(list[str], d.pop("locationMentioned"))

        mime_type = Mime(d.pop("mimeType"))

        modified_at = datetime.datetime.fromisoformat(d.pop("modifiedAt"))

        names_mentioned = cast(list[str], d.pop("namesMentioned"))

        pages = []
        _pages = d.pop("pages")
        for pages_item_data in _pages:
            pages_item = FTMDokumentPages.from_dict(pages_item_data)

            pages.append(pages_item)

        pdf_hash = d.pop("pdfHash")

        people_mentioned = cast(list[str], d.pop("peopleMentioned"))

        phone_mentioned = cast(list[str], d.pop("phoneMentioned"))

        program = d.pop("program")

        published_at = datetime.datetime.fromisoformat(d.pop("publishedAt"))

        publisher = d.pop("publisher")

        publisher_url = d.pop("publisherUrl")

        retrieved_at = datetime.datetime.fromisoformat(d.pop("retrievedAt"))

        source_url = d.pop("sourceUrl")

        summary = d.pop("summary")

        topics = cast(list[str], d.pop("topics"))

        wikidata_id = d.pop("wikidataId")

        def _parse_extension(data: object) -> None | str | Unset:
            if data is None:
                return data
            if isinstance(data, Unset):
                return data
            return cast(None | str | Unset, data)

        extension = _parse_extension(d.pop("extension", UNSET))

        def _parse_file_name(data: object) -> None | str | Unset:
            if data is None:
                return data
            if isinstance(data, Unset):
                return data
            return cast(None | str | Unset, data)

        file_name = _parse_file_name(d.pop("fileName", UNSET))

        def _parse_generator(data: object) -> None | str | Unset:
            if data is None:
                return data
            if isinstance(data, Unset):
                return data
            return cast(None | str | Unset, data)

        generator = _parse_generator(d.pop("generator", UNSET))

        def _parse_parent(data: object) -> None | str | Unset:
            if data is None:
                return data
            if isinstance(data, Unset):
                return data
            return cast(None | str | Unset, data)

        parent = _parse_parent(d.pop("parent", UNSET))

        def _parse_title(data: object) -> None | str | Unset:
            if data is None:
                return data
            if isinstance(data, Unset):
                return data
            return cast(None | str | Unset, data)

        title = _parse_title(d.pop("title", UNSET))

        dokumente_get_response_200_type_1_item = cls(
            aleph_url=aleph_url,
            author=author,
            authored_at=authored_at,
            body_text=body_text,
            companies_mentioned=companies_mentioned,
            content_hash=content_hash,
            country=country,
            crawler=crawler,
            created_at=created_at,
            date=date,
            description=description,
            email_mentioned=email_mentioned,
            encoding=encoding,
            file_size=file_size,
            iban_mentioned=iban_mentioned,
            ip_mentioned=ip_mentioned,
            keywords=keywords,
            language=language,
            location_mentioned=location_mentioned,
            mime_type=mime_type,
            modified_at=modified_at,
            names_mentioned=names_mentioned,
            pages=pages,
            pdf_hash=pdf_hash,
            people_mentioned=people_mentioned,
            phone_mentioned=phone_mentioned,
            program=program,
            published_at=published_at,
            publisher=publisher,
            publisher_url=publisher_url,
            retrieved_at=retrieved_at,
            source_url=source_url,
            summary=summary,
            topics=topics,
            wikidata_id=wikidata_id,
            extension=extension,
            file_name=file_name,
            generator=generator,
            parent=parent,
            title=title,
        )

        dokumente_get_response_200_type_1_item.additional_properties = d
        return dokumente_get_response_200_type_1_item

    @property
    def additional_keys(self) -> list[str]:
        return list(self.additional_properties.keys())

    def __getitem__(self, key: str) -> Any:
        return self.additional_properties[key]

    def __setitem__(self, key: str, value: Any) -> None:
        self.additional_properties[key] = value

    def __delitem__(self, key: str) -> None:
        del self.additional_properties[key]

    def __contains__(self, key: str) -> bool:
        return key in self.additional_properties
