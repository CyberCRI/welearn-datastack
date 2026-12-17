import html
import logging
import os
import re
from datetime import datetime, timezone
from functools import cache
from time import sleep
from typing import List
from urllib.parse import urlparse

import extruct
import requests
from bs4 import BeautifulSoup  # type: ignore
from lingua import Language, LanguageDetectorBuilder
from trafilatura import extract
from welearn_database.data.models import WeLearnDocument

from welearn_datastack.data.db_wrapper import WrapperRetrieveDocument
from welearn_datastack.data.details_dataclass.author import AuthorDetails
from welearn_datastack.exceptions import NoContent
from welearn_datastack.modules.pdf_extractor import get_pdf_content
from welearn_datastack.modules.scraping_utils import (clean_return_to_line,
                                                      clean_text)
from welearn_datastack.plugins.interface import IPluginScrapeCollector
from welearn_datastack.regular_expression import ANTI_URL_REGEX
from welearn_datastack.utils_.http_client_utils import (
    get_http_code_from_exception, get_new_https_session)

logger = logging.getLogger(__name__)

# Keep publications only (/insights/), ignore /events/, /insights-category/,
# /equipe, /contact... pages.
# Also ignore /en/ pages: they are either translations of the default French page
# or the exact same text or PDF.
ACCEPTED_PATH_PREFIXES = ("/insights/",)

# Format of schema.org "datePublished" on zenon.ngo, e.g. "Mar 04, 2025"
JSON_LD_DATE_FORMAT = "%b %d, %Y"

# Publication types as they prefix page titles, in French and English,
# normalized to their English label
PUBLICATION_TYPES = {
    "articles": "Articles",
    "rapports": "Reports",
    "reports": "Reports",
    "décryptages": "Breakdown",
    "breakdown": "Breakdown",
}

# A breakdown's PDF is a copy of its page. For the other types, the PDF is the
# full document and the page only holds a summary or an introduction.
BREAKDOWN_TYPE = "Breakdown"

# Many reports exceed the shared PDF_SIZE_FILE_LIMIT (5 MB)
ZENON_PDF_SIZE_FILE_LIMIT = 15_000_000

# A first paragraph shorter than this is often a byline or an image credit, so
# the next paragraphs are added
DESCRIPTION_MIN_CHARS = 120

# The start of a document is enough to identify its language
LANG_DETECTION_MAX_CHARS = 10_000


@cache
def get_zenon_language_detector():
    """
    French and English only detector, the languages Zenon publishes in.
    High accuracy mode on two languages costs less than low accuracy mode on all.
    """
    return LanguageDetectorBuilder.from_languages(
        Language.ENGLISH, Language.FRENCH
    ).build()


class IgnoredURL(Exception):
    """The URL is outside the collected pages (ACCEPTED_PATH_PREFIXES)."""


class ZenonCollector(IPluginScrapeCollector):
    related_corpus = "zenon"

    def __init__(self):
        super().__init__()
        self.page_delay = int(os.environ.get("PAGE_DELAY", 10))
        self.tika_address = os.environ.get("TIKA_ADDRESS", "http://localhost:9998")

    @staticmethod
    def _check_url(url: str) -> None:
        """
        :raises IgnoredURL: the URL is outside ACCEPTED_PATH_PREFIXES
        """
        if not urlparse(url).path.startswith(ACCEPTED_PATH_PREFIXES):
            raise IgnoredURL(
                f"{url} is outside the collected paths {ACCEPTED_PATH_PREFIXES}"
            )

    def _get_document(self, url: str) -> str:
        client = get_new_https_session()
        logger.info(
            f"Waiting for {self.page_delay} seconds before scraping the next page to avoid being blocked by the server",
        )
        sleep(self.page_delay)
        resp = client.get(url)
        resp.raise_for_status()
        return resp.text

    @staticmethod
    def _get_full_content(html_text: str) -> str:
        """
        Main text of the page, cleaned.
        :raises NoContent: no text could be extracted
        """
        content = extract(filecontent=html_text)
        if not content:
            raise NoContent
        return clean_text(clean_return_to_line(content))

    @staticmethod
    def _get_pdf_url(html_text: str) -> str | None:
        """
        URL of the publication's PDF, behind the download button.
        :return: the PDF URL, or None if the page has no download button
        """
        soup = BeautifulSoup(html_text, "html.parser")
        for link in soup.find_all("a", href=True, class_="w-button"):
            if urlparse(link["href"]).path.lower().endswith(".pdf"):
                return link["href"]
        return None

    def _get_pdf_content(self, document: WeLearnDocument, pdf_url: str) -> str | None:
        """
        :return: the PDF text, or None if it cannot be retrieved or has no text
        """
        try:
            pdf_content = get_pdf_content(
                pdf_url=pdf_url,
                tika_address=self.tika_address,
                pdf_size_file_limit=ZENON_PDF_SIZE_FILE_LIMIT,
            )
        except Exception as e:
            logger.warning(
                f"Cannot get the PDF of {document.url} ({pdf_url}), the page content is used instead: {e}"
            )
            return None
        if not pdf_content.strip():
            logger.warning(
                f"The PDF of {document.url} ({pdf_url}) has no text, the page content is used instead"
            )
            return None
        return pdf_content

    def _set_content(self, document: WeLearnDocument, html_document: str):
        """
        Set full_content and description:
        - with a PDF: full_content is the PDF text, description is the page text
        - otherwise: full_content is the page text, description is the page's meta
          description or first paragraphs
        Breakdowns never use their PDF, as it holds the same text as the page.
        """
        if document.details is None:
            document.details = {}

        pdf_url = None
        if document.details.get("type") != BREAKDOWN_TYPE:
            pdf_url = self._get_pdf_url(html_document)
        pdf_content = self._get_pdf_content(document, pdf_url) if pdf_url else None

        if pdf_content is None:
            document.full_content = self._get_full_content(html_document)
            document.description = self._get_page_description(
                html_document, document.title
            )
            document.details["content_from_pdf"] = False
            return

        document.full_content = pdf_content
        document.details["content_from_pdf"] = True
        document.details["pdf_url"] = pdf_url
        # The page is a summary or an introduction of the PDF
        try:
            document.description = self._get_full_content(html_document)
        except NoContent:
            document.description = self._get_page_description(
                html_document, document.title
            )

    @staticmethod
    def _detect_language(text: str) -> tuple[str | None, float]:
        """
        Detect the language of the start of the text, without its URLs: reference
        lists full of URLs mislead the detector.
        :return: ISO 639-1 code and confidence, or (None, 0.0) if undetectable
        """
        sample = re.sub(ANTI_URL_REGEX, " ", text).strip() or text
        top = get_zenon_language_detector().compute_language_confidence_values(
            sample[:LANG_DETECTION_MAX_CHARS]
        )[0]
        if top.value == 0:
            return None, 0.0
        return top.language.iso_code_639_1.name.lower(), top.value

    def _set_language(self, document: WeLearnDocument):
        """
        Set lang from the content, and the content_and_description_lang details.
        Setting lang skips the collector's shared detection, which would fill them.
        :raises NoContent: the language of the content cannot be detected
        """
        content_lang, content_confidence = self._detect_language(document.full_content)
        if content_lang is None:
            raise NoContent("Cannot detect the language of the content")
        desc_lang, desc_confidence = self._detect_language(document.description or "")
        document.lang = content_lang
        document.details["content_and_description_lang"] = {
            "are_different": content_lang != desc_lang,
            "description": {"language": desc_lang, "confidence": desc_confidence},
            "content": {"language": content_lang, "confidence": content_confidence},
        }

    def _get_page_description(self, html_document: str, title: str) -> str:
        """
        Meta description of the page. It is often empty on zenon.ngo, so it falls
        back to the first paragraphs, as a description is mandatory.
        """
        soup = BeautifulSoup(html_document, "html.parser")
        description = self._get_meta_content(
            soup, name="description"
        ) or self._get_meta_content(soup, property="og:description")
        if not description:
            description = self._get_description_from_paragraphs(html_document, title)
        return description

    @staticmethod
    def _get_description_from_paragraphs(html_text: str, title: str = "") -> str:
        """
        First paragraphs of the page, joined until DESCRIPTION_MIN_CHARS is
        reached. The title is skipped, as it may be extracted as a paragraph.
        Paragraphs are split from a raw extraction of the page, as the cleaning of
        full_content removes line breaks.
        """
        content = extract(filecontent=html_text) or ""
        paragraphs: list[str] = []
        for paragraph in content.split("\n"):
            paragraph = clean_text(paragraph)
            if not paragraph or paragraph == title:
                continue
            paragraphs.append(paragraph)
            if len(" ".join(paragraphs)) >= DESCRIPTION_MIN_CHARS:
                break
        return " ".join(paragraphs)

    @staticmethod
    def _get_json_ld_article(html_text: str, base_url: str) -> dict:
        """schema.org article of the page (headline, datePublished, author)."""
        data: dict = extruct.extract(html_text, base_url=base_url, syntaxes=["json-ld"])
        for item in data.get("json-ld", []):
            if item.get("@type") in ("BlogPosting", "Article", "NewsArticle"):
                return item
        return {}

    @staticmethod
    def _get_meta_content(soup: BeautifulSoup, **attrs) -> str:
        tag = soup.find("meta", attrs=attrs)
        if not tag:
            return ""
        return (tag.get("content") or "").strip()

    @staticmethod
    def _parse_date(value: str) -> int | None:
        """
        :return: UTC timestamp of a JSON-LD date, or None if not recognized
        """
        try:
            dt = datetime.strptime(value.strip(), JSON_LD_DATE_FORMAT)
        except (AttributeError, ValueError):
            logger.warning(f"Unrecognized publication date: {value!r}")
            return None
        return int(dt.replace(tzinfo=timezone.utc).timestamp())

    def _compute_metadata(self, document: WeLearnDocument, html_document: str):
        """Set title and details: publication date, type and authors."""
        soup = BeautifulSoup(html_document, "html.parser")
        article = self._get_json_ld_article(html_document, document.url)

        # The <title> and og:title are prefixed with the publication type,
        # e.g. "Rapports - Decarbonizing steel production"
        page_title = self._get_meta_content(soup, property="og:title")
        if not page_title and soup.title and soup.title.string:
            page_title = soup.title.string.strip()
        pub_type, sep, title_without_type = page_title.partition(" - ")
        if not sep:
            pub_type, title_without_type = "", page_title

        # The JSON-LD headline keeps HTML entities, e.g. "Hydrogène vert &amp; ..."
        document.title = html.unescape(
            article.get("headline") or title_without_type
        ).strip()

        details: dict = {}
        publication_date = self._parse_date(article.get("datePublished", ""))
        if publication_date is not None:
            details["publication_date"] = publication_date
        if pub_type:
            pub_type = pub_type.strip()
            details["type"] = PUBLICATION_TYPES.get(pub_type.lower(), pub_type)
        author_name = (article.get("author") or {}).get("name")
        if author_name:
            details["authors"] = [AuthorDetails(name=author_name, misc="")]
        document.details = details

    def run(self, documents: list[WeLearnDocument]) -> list[WrapperRetrieveDocument]:
        logger.info("Running ZenonCollector plugin")
        ret: List[WrapperRetrieveDocument] = []
        for document in documents:
            try:
                self._check_url(document.url)
                html_document = self._get_document(document.url)
                self._compute_metadata(html_document=html_document, document=document)
                self._set_content(document, html_document)
                self._set_language(document)
            except IgnoredURL as e:
                logger.info(f"Document {document.url} skipped: {e}")
                ret.append(
                    WrapperRetrieveDocument(
                        document=document,
                        error_info=f"From Document Hub Collector, URL ignored: {e}",
                        http_error_code=204,
                    )
                )
                continue
            except NoContent as e:
                logger.warning(
                    f"Document {document.url} skipped due to no content: {e}"
                )
                ret.append(
                    WrapperRetrieveDocument(
                        document=document,
                        error_info=f"From Document Hub Collector, no content: {e}",
                        http_error_code=204,
                    )
                )
                continue
            except requests.HTTPError as e:
                http_code = get_http_code_from_exception(e)
                logger.exception(
                    f"Document {document.url} skipped due to HTTP error {http_code}: {e}"
                )
                ret.append(
                    WrapperRetrieveDocument(
                        document=document,
                        error_info=f"From Document Hub Collector, HTTP error {http_code}: {e}",
                        http_error_code=http_code,
                    )
                )
                continue
            except Exception as e:
                # Any other error (timeout, parsing...) only fails this document,
                # not the whole batch
                logger.exception(
                    f"Document {document.url} skipped due to an error: {e}"
                )
                ret.append(
                    WrapperRetrieveDocument(
                        document=document,
                        error_info=f"From Document Hub Collector, error: {e}",
                    )
                )
                continue
            ret.append(
                WrapperRetrieveDocument(
                    document=document,
                )
            )
        return ret
