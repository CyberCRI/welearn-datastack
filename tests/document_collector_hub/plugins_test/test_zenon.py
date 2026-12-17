import unittest
from unittest.mock import patch

import requests
from welearn_database.data.models import WeLearnDocument

from welearn_datastack.data.details_dataclass.author import AuthorDetails
from welearn_datastack.exceptions import NoContent, PDFFileSizeExceedLimit
from welearn_datastack.plugins.scrapers import ZenonCollector
from welearn_datastack.plugins.scrapers.zenon import ZENON_PDF_SIZE_FILE_LIMIT

PAGE_TEMPLATE = """<html lang="fr"><head>
<title>Rapports - Decarbonizing steel production</title>
<meta content="{description}" name="description">
<meta content="Rapports - Decarbonizing steel production" property="og:title">
<meta content="{description}" property="og:description">
<script type="application/ld+json">
{{"@context": "https://schema.org", "@type": "BlogPosting",
  "headline": "Decarbonizing steel production",
  "author": {{"@type": "Organization", "name": "Zenon Research"}},
  "datePublished": "Mar 04, 2025"}}
</script>
</head><body><article>
<h1>Decarbonizing steel production</h1>
<p>L'acier est essentiel à la civilisation moderne, mais sa production, qui dépend encore largement du charbon, est un des plus grands contributeurs au changement climatique.</p>
<p>L'industrie sidérurgique européenne se trouve à un tournant, confrontée à des coûts énergétiques élevés et à la nécessité de réduire ses émissions de carbone.</p>
</article></body></html>"""

URL = "https://www.zenon.ngo/insights/decarbonizing-steel-production"
PDF_URL = "https://cdn.prod.website-files.com/x/Rapport%20acier.pdf"
REPORT_PAGE = PAGE_TEMPLATE.format(description="Is hydrogen the only lever?").replace(
    "</article>",
    f'</article><a class="button w-button" href="{PDF_URL}">Télécharger</a>',
)


class TestZenonCollector(unittest.TestCase):
    def setUp(self):
        self.collector = ZenonCollector()

    def test__compute_metadata(self):
        wldoc = WeLearnDocument(url=URL)
        html_document = PAGE_TEMPLATE.format(description="Is hydrogen the only lever?")

        self.collector._compute_metadata(wldoc, html_document)

        self.assertEqual(wldoc.title, "Decarbonizing steel production")
        self.assertEqual(wldoc.details["publication_date"], 1741046400)
        self.assertEqual(wldoc.details["type"], "Reports")
        self.assertEqual(
            wldoc.details["authors"], [AuthorDetails(name="Zenon Research", misc="")]
        )

    def test__compute_metadata_unescapes_title(self):
        wldoc = WeLearnDocument(url=URL)
        html_document = PAGE_TEMPLATE.format(description="").replace(
            '"headline": "Decarbonizing steel production"',
            '"headline": "Hydrogène vert &amp; Hydrogène bas carbone"',
        )

        self.collector._compute_metadata(wldoc, html_document)

        self.assertEqual(wldoc.title, "Hydrogène vert & Hydrogène bas carbone")

    def test__get_page_description(self):
        html_document = PAGE_TEMPLATE.format(description="Is hydrogen the only lever?")

        description = self.collector._get_page_description(
            html_document, "Decarbonizing steel production"
        )

        self.assertEqual(description, "Is hydrogen the only lever?")

    def test__get_page_description_empty_falls_back_to_first_paragraph(self):
        html_document = PAGE_TEMPLATE.format(description="")

        description = self.collector._get_page_description(
            html_document, "Decarbonizing steel production"
        )

        self.assertTrue(description.startswith("L'acier est essentiel"))
        self.assertNotIn("sidérurgique", description)

    def test__get_description_from_paragraphs_adds_paragraphs_after_byline(self):
        html_document = """<html><body><article>
        <h1>Hydrogène vert &amp; Hydrogène bas carbone</h1>
        <p><em>Par Elsie Nakhle, analyste de Zenon Research</em></p>
        <p>L'hydrogène est souvent présenté comme un vecteur énergétique clé.</p>
        <p>Il existe différents types d'hydrogène, dont l'hydrogène vert et l'hydrogène bas carbone.</p>
        <p>Leur production repose sur des sources d'énergie différentes.</p>
        </article></body></html>"""

        description = self.collector._get_description_from_paragraphs(
            html_document, "Hydrogène vert & Hydrogène bas carbone"
        )

        self.assertEqual(
            description,
            "Par Elsie Nakhle, analyste de Zenon Research "
            "L'hydrogène est souvent présenté comme un vecteur énergétique clé. "
            "Il existe différents types d'hydrogène, dont l'hydrogène vert et "
            "l'hydrogène bas carbone.",
        )

    def test__get_description_from_paragraphs_short_page(self):
        html_document = """<html><body><article>
        <h1>Titre</h1><p>Par Elsie Nakhle, analyste de Zenon Research</p>
        </article></body></html>"""

        description = self.collector._get_description_from_paragraphs(
            html_document, "Titre"
        )

        self.assertEqual(description, "Par Elsie Nakhle, analyste de Zenon Research")

    def test__parse_date_unrecognized(self):
        self.assertIsNone(self.collector._parse_date("04/03/2025"))

    def test__get_pdf_url(self):
        html_document = """<html><body>
        <a href="https://ember-climate.org/report.pdf">source</a>
        <a class="button w-button" href="https://cdn.prod.website-files.com/x/Rapport%20acier.pdf">Télécharger</a>
        </body></html>"""

        self.assertEqual(
            self.collector._get_pdf_url(html_document),
            "https://cdn.prod.website-files.com/x/Rapport%20acier.pdf",
        )

    def test__get_pdf_url_ignores_cited_pdfs(self):
        html_document = """<html><body>
        <a href="https://ember-climate.org/report.pdf">source</a>
        </body></html>"""

        self.assertIsNone(self.collector._get_pdf_url(html_document))

    @patch("welearn_datastack.plugins.scrapers.zenon.get_pdf_content")
    def test__set_content_uses_pdf_except_for_breakdowns(self, mock_get_pdf_content):
        mock_get_pdf_content.return_value = "full document content from the PDF file"

        for pub_type in ["Reports", "Articles"]:
            with self.subTest(pub_type=pub_type):
                wldoc = WeLearnDocument(url=URL, details={"type": pub_type})

                self.collector._set_content(wldoc, REPORT_PAGE)

                self.assertEqual(
                    wldoc.full_content, "full document content from the PDF file"
                )
                self.assertTrue(wldoc.details["content_from_pdf"])
                self.assertEqual(wldoc.details["pdf_url"], PDF_URL)
                # The page is a summary of the PDF: it becomes the description
                self.assertIn("L'acier est essentiel", wldoc.description)
                self.assertIn("sidérurgique", wldoc.description)

        mock_get_pdf_content.assert_called_with(
            pdf_url=PDF_URL,
            tika_address=self.collector.tika_address,
            pdf_size_file_limit=ZENON_PDF_SIZE_FILE_LIMIT,
        )

    @patch("welearn_datastack.plugins.scrapers.zenon.get_pdf_content")
    def test__set_content_breakdown_uses_page(self, mock_get_pdf_content):
        wldoc = WeLearnDocument(url=URL, details={"type": "Breakdown"})

        self.collector._set_content(wldoc, REPORT_PAGE)

        self.assertIn("L'acier est essentiel", wldoc.full_content)
        self.assertEqual(wldoc.description, "Is hydrogen the only lever?")
        self.assertFalse(wldoc.details["content_from_pdf"])
        mock_get_pdf_content.assert_not_called()

    @patch("welearn_datastack.plugins.scrapers.zenon.get_pdf_content")
    def test__set_content_pdf_error_falls_back_to_page(self, mock_get_pdf_content):
        wldoc = WeLearnDocument(url=URL, details={"type": "Reports"})
        mock_get_pdf_content.side_effect = PDFFileSizeExceedLimit("too big")

        self.collector._set_content(wldoc, REPORT_PAGE)

        self.assertIn("L'acier est essentiel", wldoc.full_content)
        self.assertEqual(wldoc.description, "Is hydrogen the only lever?")
        self.assertFalse(wldoc.details["content_from_pdf"])
        self.assertNotIn("pdf_url", wldoc.details)

    @patch("welearn_datastack.plugins.scrapers.zenon.get_pdf_content")
    def test__set_content_empty_pdf_falls_back_to_page(self, mock_get_pdf_content):
        wldoc = WeLearnDocument(url=URL, details={"type": "Reports"})
        mock_get_pdf_content.return_value = " \n "

        self.collector._set_content(wldoc, REPORT_PAGE)

        self.assertIn("L'acier est essentiel", wldoc.full_content)
        self.assertEqual(wldoc.description, "Is hydrogen the only lever?")
        self.assertFalse(wldoc.details["content_from_pdf"])
        self.assertNotIn("pdf_url", wldoc.details)

    def test__detect_language(self):
        cases = {
            "en": "Nuclear power has undeniable advantages for the energy transition.",
            "fr": "L'énergie nucléaire a des atouts indéniables pour la transition.",
        }
        for lang, text in cases.items():
            with self.subTest(lang=lang):
                self.assertEqual(ZenonCollector._detect_language(text)[0], lang)

    def test__detect_language_only_en_or_fr(self):
        # Detected as Slovak by the shared all-languages detector
        text = (
            "Small Modular Reactors cover a wide power range. Concept Power (MW) "
            "Designer Country Status NuScale 50 x 12 NuScale Power United States "
            "Licensing KLT-40S 70 OKBM Afrikantov Russia Operating"
        )
        self.assertEqual(ZenonCollector._detect_language(text)[0], "en")

    def test__detect_language_ignores_urls(self):
        text = (
            "Les centrales à charbon ferment progressivement en Europe. "
            + "https://www.example.org/report/coal-phase-out " * 20
        )
        self.assertEqual(ZenonCollector._detect_language(text)[0], "fr")

    def test__detect_language_undetectable(self):
        self.assertEqual(ZenonCollector._detect_language("123 456"), (None, 0.0))

    def test__set_language(self):
        wldoc = WeLearnDocument(
            url=URL,
            full_content="Nuclear power has undeniable advantages for the energy transition.",
            description="L'énergie nucléaire a des atouts indéniables pour la transition.",
            details={},
        )

        self.collector._set_language(wldoc)

        self.assertEqual(wldoc.lang, "en")
        lang_details = wldoc.details["content_and_description_lang"]
        self.assertTrue(lang_details["are_different"])
        self.assertEqual(lang_details["content"]["language"], "en")
        self.assertEqual(lang_details["description"]["language"], "fr")
        # The confidence is the detected language's, not the runner-up's
        self.assertGreater(lang_details["content"]["confidence"], 0.5)
        self.assertGreater(lang_details["description"]["confidence"], 0.5)

    def test__set_language_undetectable_content(self):
        wldoc = WeLearnDocument(
            url=URL,
            full_content="123 456 " * 20,
            description="Une description.",
            details={},
        )

        with self.assertRaises(NoContent):
            self.collector._set_language(wldoc)

    @patch.object(ZenonCollector, "_compute_metadata")
    @patch.object(ZenonCollector, "_get_full_content")
    @patch.object(ZenonCollector, "_get_document")
    def test_run_success(
        self,
        mock_get_document,
        mock_get_full_content,
        mock_compute_metadata,
    ):
        html_document = "<html>ok</html>"
        wldoc = WeLearnDocument(url="https://www.zenon.ngo/insights/doc")
        mock_get_document.return_value = html_document
        mock_get_full_content.return_value = "full content lorem ipsum ipsum"

        ret = self.collector.run([wldoc])

        self.assertEqual(len(ret), 1)
        self.assertFalse(ret[0].is_error)
        self.assertIs(ret[0].document, wldoc)
        self.assertEqual(wldoc.full_content, "full content lorem ipsum ipsum")
        self.assertIn(wldoc.lang, ("en", "fr"))
        self.assertIn("content_and_description_lang", wldoc.details)
        mock_get_document.assert_called_once_with(wldoc.url)
        mock_get_full_content.assert_called_once_with(html_document)
        mock_compute_metadata.assert_called_once_with(
            html_document=html_document, document=wldoc
        )

    @patch.object(ZenonCollector, "_get_document")
    def test_run_ignored_url(self, mock_get_document):
        urls = [
            "https://www.zenon.ngo/events/attenuation-et-adaptation",
            "https://www.zenon.ngo/en/insights/decarbonizing-steel-production",
            "https://www.zenon.ngo/en/insights-category/reports",
            "https://www.zenon.ngo/equipe",
            "https://www.zenon.ngo",
        ]

        ret = self.collector.run([WeLearnDocument(url=url) for url in urls])

        self.assertEqual(len(ret), len(urls))
        for wrapper in ret:
            self.assertTrue(wrapper.is_error)
            self.assertEqual(wrapper.http_error_code, 204)
            self.assertIn("URL ignored", wrapper.error_info)
        mock_get_document.assert_not_called()

    @patch.object(ZenonCollector, "_compute_metadata")
    @patch.object(ZenonCollector, "_get_full_content")
    @patch.object(ZenonCollector, "_get_document")
    def test_run_no_content(
        self,
        mock_get_document,
        mock_get_full_content,
        mock_compute_metadata,
    ):
        wldoc = WeLearnDocument(url="https://www.zenon.ngo/insights/no-content")
        mock_get_document.return_value = "<html>empty</html>"
        mock_get_full_content.side_effect = NoContent(
            "No content found in this document"
        )

        ret = self.collector.run([wldoc])

        self.assertEqual(len(ret), 1)
        self.assertTrue(ret[0].is_error)
        self.assertEqual(ret[0].http_error_code, 204)
        self.assertIn("no content", ret[0].error_info.lower())
        # Metadata is computed first: the publication type decides where the content comes from
        mock_compute_metadata.assert_called_once()

    @patch("welearn_datastack.plugins.scrapers.zenon.get_http_code_from_exception")
    @patch.object(ZenonCollector, "_compute_metadata")
    @patch.object(ZenonCollector, "_get_full_content")
    @patch.object(ZenonCollector, "_get_document")
    def test_run_http_error(
        self,
        mock_get_document,
        mock_get_full_content,
        mock_compute_metadata,
        mock_get_http_code_from_exception,
    ):
        wldoc = WeLearnDocument(url="https://www.zenon.ngo/insights/http-error")
        mock_get_document.side_effect = requests.HTTPError("bad gateway")
        mock_get_http_code_from_exception.return_value = 502

        ret = self.collector.run([wldoc])

        self.assertEqual(len(ret), 1)
        self.assertTrue(ret[0].is_error)
        self.assertEqual(ret[0].http_error_code, 502)
        self.assertIn("HTTP error 502", ret[0].error_info)
        mock_get_http_code_from_exception.assert_called_once()
        mock_get_full_content.assert_not_called()
        mock_compute_metadata.assert_not_called()

    @patch.object(ZenonCollector, "_compute_metadata")
    @patch.object(ZenonCollector, "_get_full_content")
    @patch.object(ZenonCollector, "_get_document")
    def test_run_unexpected_error_only_fails_its_document(
        self,
        mock_get_document,
        mock_get_full_content,
        mock_compute_metadata,
    ):
        failing = WeLearnDocument(url="https://www.zenon.ngo/insights/timeout")
        working = WeLearnDocument(url="https://www.zenon.ngo/insights/doc")
        mock_get_document.side_effect = [
            requests.ConnectionError("connection reset"),
            "<html>ok</html>",
        ]
        mock_get_full_content.return_value = "full content lorem ipsum ipsum"

        ret = self.collector.run([failing, working])

        self.assertEqual(len(ret), 2)
        self.assertTrue(ret[0].is_error)
        self.assertIsNone(ret[0].http_error_code)
        self.assertIn("connection reset", ret[0].error_info)
        self.assertFalse(ret[1].is_error)
        self.assertEqual(working.full_content, "full content lorem ipsum ipsum")
