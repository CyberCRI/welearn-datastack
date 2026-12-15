import json
import os
import unittest
from unittest.mock import MagicMock, patch

from welearn_database.data.models import WeLearnDocument

from welearn_datastack.data.db_wrapper import WrapperRawData, WrapperRetrieveDocument
from welearn_datastack.data.source_models.open_alex import (
    Affiliation,
    Author,
    Authorship,
    BestOaLocation,
    Domain,
    Field,
    Ids,
    Institution,
    Keyword,
    Location,
    Meta,
    OpenAccess,
    OpenAlexModel,
    OpenAlexResult,
    Source,
    Source1,
    Subfield,
    Topic,
)
from welearn_datastack.plugins.rest_requesters.open_alex import OpenAlexCollector

# Helper to build a minimal valid OpenAlexResult


def build_openalex_result(
    url: str = "https://openalex.org/W123",
    doi: str = "https://doi.org/10.1234/example",
    title: str = "Sample Title",
):
    ids = Ids(openalex=url, doi=doi, mag="", pmid="", pmcid="")
    author = Author(id="A1", display_name="John Doe", orcid=None)
    institution = Institution(
        id="I1", display_name="Inst", ror="", country_code=None, type="uni", lineage=[]
    )
    affiliation = Affiliation(raw_affiliation_string="Inst", institution_ids=["I1"])
    authorship = Authorship(
        author_position="first",
        author=author,
        institutions=[institution],
        countries=["FR"],
        is_corresponding=True,
        raw_author_name="John Doe",
        raw_affiliation_strings=["Inst"],
        affiliations=[affiliation],
    )
    open_access = OpenAccess(
        is_oa=True,
        oa_status="gold",
        oa_url="https://openalex.org/oa",
        any_repository_has_fulltext=True,
    )
    source = Source(
        id="S1",
        display_name="Source",
        issn_l="1234-5678",
        issn=["1234-5678"],
        is_oa=True,
        is_in_doaj=True,
        is_indexed_in_scopus=True,
        is_core=True,
        host_organization=None,
        host_organization_name=None,
        host_organization_lineage=[],
        host_organization_lineage_names=[],
        type="journal",
    )
    best_oa_location = BestOaLocation(
        is_oa=True,
        landing_page_url="https://openalex.org/landing",
        pdf_url="https://openalex.org/pdf",
        source=source,
        license="cc-by",
        license_id="cc-by",
        version="publishedVersion",
        is_accepted=True,
        is_published=True,
    )
    subfield = Subfield(id="sf1", display_name="Subfield")
    field = Field(id="f1", display_name="Field")
    domain = Domain(id="d1", display_name="Domain")
    topic = Topic(
        id="t1",
        display_name="Topic",
        score=1.0,
        subfield=subfield,
        field=field,
        domain=domain,
    )
    keyword = Keyword(id="k1", display_name="Keyword", score=1.0)
    source1 = Source1(
        id="S1",
        display_name="Source",
        issn_l="1234-5678",
        issn=["1234-5678"],
        is_oa=True,
        is_in_doaj=True,
        is_indexed_in_scopus=True,
        is_core=True,
        host_organization=None,
        host_organization_name=None,
        host_organization_lineage=["/org1"],
        host_organization_lineage_names=["Org1"],
        type="journal",
    )
    location = Location(
        is_oa=True,
        landing_page_url="https://openalex.org/landing",
        pdf_url="https://openalex.org/pdf",
        source=source1,
        license="cc-by",
        license_id="cc-by",
        version="publishedVersion",
        is_accepted=True,
        is_published=True,
    )
    return OpenAlexResult(
        title=title,
        ids=ids,
        language="en",
        publication_date="2022-01-01",
        authorships=[authorship],
        open_access=open_access,
        best_oa_location=best_oa_location,
        abstract_inverted_index={"Background": [0], "study": [1]},
        type="journal-article",
        topics=[topic],
        keywords=[keyword],
        referenced_works=["W2"],
        related_works=["W3"],
        locations=[location],
    )


class TestOpenAlexCollector(unittest.TestCase):
    def setUp(self):
        os.environ["TEAM_EMAIL"] = "team@openalex.org"
        self.collector = OpenAlexCollector()
        self.welearn_doc = WeLearnDocument(
            url="https://openalex.org/W123",
            title="Doc",
            description="",
            full_content="",
            details={},
        )

    # Test _invert_abstract returns correct string
    def test_invert_abstract_returns_correct_string(self):
        inv = {"Background": [0], "study": [1]}
        result = self.collector._invert_abstract(inv)
        self.assertEqual(result, "Background study")

    # Test _generate_api_query_params returns expected dict
    def test_generate_api_query_params_returns_expected_dict(self):
        params = self.collector._generate_api_query_params(
            ["https://openalex.org/W123"], 10
        )
        self.assertIn("filter", params)
        self.assertIn("per_page", params)
        self.assertIn("mailto", params)
        self.assertIn("select", params)
        self.assertEqual(params["per_page"], 10)
        self.assertEqual(params["mailto"], "team@openalex.org")

    # Test _remove_useless_first_word removes word if present
    def test_remove_useless_first_word_removes_word(self):
        s = self.collector._remove_useless_first_word(
            "Background Study of X", ["Background"]
        )
        self.assertEqual(s, "Study of X")

    # Test _remove_useless_first_word returns original if not present
    def test_remove_useless_first_word_returns_original(self):
        s = self.collector._remove_useless_first_word("Study of X", ["Background"])
        self.assertEqual(s, "Study of X")

    # Test _transform_topics returns correct structure
    def test_transform_topics_returns_correct_structure(self):
        topics = [
            Topic(
                id="t1",
                display_name="Topic",
                domain=Domain(id="d1", display_name="Domain"),
                field=Field(id="f1", display_name="Field"),
                subfield=Subfield(id="sf1", display_name="Subfield"),
                score=1.0,
            )
        ]
        result = self.collector._transform_topics(topics)
        self.assertTrue(any(x.external_depth_name == "domain" for x in result))
        self.assertTrue(any(x.external_depth_name == "topic" for x in result))

    # Test _update_welearn_document returns a WeLearnDocument with expected values
    @patch("welearn_datastack.plugins.rest_requesters.open_alex.get_pdf_content")
    def test_update_welearn_document_returns_expected_document(self, mock_pdf):
        openalex_result = build_openalex_result()
        mock_pdf.return_value = "Lorem ipsum dolor sit amet, consectetur adipiscing elit, sed do eiusmod tempor incididunt ut labore et dolore magna aliqua. Ut enim ad minim veniam, quis nostrud exercitation ullamco laboris nisi ut aliquip ex ea commodo consequat. Duis aute irure dolor in reprehenderit in voluptate velit esse cillum dolore eu fugiat nulla pariatur. Excepteur sint occaecat cupidatat non proident, sunt in culpa qui officia deserunt mollit anim id est laborum."
        wrapper = WrapperRawData(document=self.welearn_doc, raw_data=openalex_result)
        doc = self.collector._update_welearn_document(wrapper)
        self.assertEqual(doc.title, openalex_result.title)
        self.assertIn("publication_date", doc.details)
        self.assertEqual(doc.details["type"], openalex_result.type)
        self.assertTrue(doc.details["content_from_pdf"])
        self.assertIn("license_url", doc.details)
        self.assertEqual(
            doc.details["issn"], openalex_result.best_oa_location.source.issn_l
        )
        self.assertEqual(
            doc.details["authors"][0]["name"],
            openalex_result.authorships[0].author.display_name,
        )
        self.assertEqual(doc.external_id, "10.1234/example")
        self.assertEqual(doc.external_id_type, "doi")

    # Test _update_welearn_document raises on closed access
    @patch("welearn_datastack.plugins.rest_requesters.open_alex.get_new_https_session")
    def test_update_welearn_document_raises_on_closed_access(self, mock_session):
        openalex_result = build_openalex_result()
        openalex_result.open_access.is_oa = False
        wrapper = WrapperRawData(document=self.welearn_doc, raw_data=openalex_result)
        # Mock any network call that could be triggered (e.g. PDF download)
        mock_session.return_value.get.return_value = MagicMock()
        with self.assertRaises(Exception):
            self.collector._update_welearn_document(wrapper)

    # Test run returns WrapperRetrieveDocument with correct document and error_info for missing url
    @patch("welearn_datastack.plugins.rest_requesters.open_alex.get_new_https_session")
    def test_run_returns_error_for_missing_url(self, mock_session):
        # Simulate OpenAlex returns no results
        mock_http = MagicMock()
        mock_http.get.return_value.json.return_value = {"results": []}
        mock_http.get.return_value.raise_for_status = lambda: None
        mock_session.return_value = mock_http
        result = self.collector.run([self.welearn_doc])
        self.assertEqual(len(result), 1)
        self.assertIsInstance(result[0], WrapperRetrieveDocument)
        self.assertIn("not returned", result[0].error_info)

    # Test run returns WrapperRetrieveDocument with document on success
    @patch("welearn_datastack.plugins.rest_requesters.open_alex.get_new_https_session")
    @patch.object(OpenAlexCollector, "_update_welearn_document")
    def test_run_returns_document_on_success(self, mock_update, mock_session):
        openalex_result = build_openalex_result()
        mock_http = MagicMock()
        mock_http.get.return_value.json.return_value = json.loads(
            OpenAlexModel(
                meta=Meta(
                    count=0, db_response_time_ms=0, page=0, per_page=0, groups_count={}
                ),
                results=[json.loads(openalex_result.model_dump_json())],
                group_by=[],
            ).model_dump_json()
        )
        mock_http.get.return_value.raise_for_status = lambda: None
        mock_session.return_value = mock_http
        mock_update.return_value = self.welearn_doc
        result = self.collector.run([self.welearn_doc])
        self.assertEqual(len(result), 1)
        self.assertIsInstance(result[0], WrapperRetrieveDocument)
        self.assertEqual(result[0].document, self.welearn_doc)
        self.assertIsNone(result[0].error_info)

    # Test run returns error on API exception
    @patch("welearn_datastack.plugins.rest_requesters.open_alex.get_new_https_session")
    @patch(
        "welearn_datastack.plugins.rest_requesters.open_alex.get_http_code_from_exception",
        return_value=500,
    )
    def test_run_returns_error_on_api_exception(self, mock_code, mock_session):
        mock_http = MagicMock()
        mock_http.get.side_effect = Exception("API error")
        mock_session.return_value = mock_http
        result = self.collector.run([self.welearn_doc])
        self.assertEqual(len(result), 1)
        self.assertIsInstance(result[0], WrapperRetrieveDocument)
        self.assertEqual(result[0].http_error_code, 500)
        self.assertIn(
            "Error while trying to get contents from OpenAlex API", result[0].error_info
        )

    @patch("welearn_datastack.plugins.rest_requesters.open_alex.get_pdf_content")
    def test__resolve_full_content_from_pdf(self, mock_get_pdf_content):
        mock_get_pdf_content.return_value = "content of the document from a fake PDF"
        openalex_result = build_openalex_result()
        wrapper = WrapperRawData(document=self.welearn_doc, raw_data=openalex_result)
        description = "fake description"
        result = self.collector._resolve_full_content(
            document_desc=description, wrapper=wrapper
        )
        self.assertEqual(result[0], "content of the document from a fake PDF")
        self.assertTrue(result[1])

    @patch("welearn_datastack.plugins.rest_requesters.open_alex.get_pdf_content")
    def test__resolve_full_content_from_desc(self, mock_get_pdf_content):
        openalex_result = build_openalex_result()
        wrapper = WrapperRawData(document=self.welearn_doc, raw_data=openalex_result)
        wrapper.raw_data.best_oa_location.pdf_url = None  # Simulate no PDF available
        description = "fake description"
        result = self.collector._resolve_full_content(
            document_desc=description, wrapper=wrapper
        )
        self.assertEqual(result[0], description)
        self.assertFalse(result[1])

    @patch("welearn_datastack.plugins.rest_requesters.open_alex.get_pdf_content")
    def test__resolve_full_content_exception_from_pdf_get(self, mock_get_pdf_content):
        mock_get_pdf_content.side_effect = Exception("PDF download error")
        openalex_result = build_openalex_result()
        wrapper = WrapperRawData(document=self.welearn_doc, raw_data=openalex_result)
        description = "fake description"
        result = self.collector._resolve_full_content(
            document_desc=description, wrapper=wrapper
        )
        self.assertEqual(result[0], description)
        self.assertFalse(result[1])


def build_raw_result(url: str) -> dict:
    """A valid OpenAlex work as the API returns it (plain JSON dict)."""
    return json.loads(build_openalex_result(url=url).model_dump_json())


class OpenAlexRunTestCase(unittest.TestCase):
    """
    Base for the run() tests: mocked OpenAlex API and document update
    """

    def setUp(self):
        os.environ["TEAM_EMAIL"] = "team@openalex.org"
        self.collector = OpenAlexCollector()

        session_patcher = patch(
            "welearn_datastack.plugins.rest_requesters.open_alex.get_new_https_session"
        )
        self.mock_session = session_patcher.start()
        self.addCleanup(session_patcher.stop)

        update_patcher = patch.object(
            OpenAlexCollector,
            "_update_welearn_document",
            side_effect=lambda wrapper: wrapper.document,
        )
        self.mock_update = update_patcher.start()
        self.addCleanup(update_patcher.stop)

    @staticmethod
    def _docs(*work_ids: str) -> list[WeLearnDocument]:
        return [
            WeLearnDocument(url=f"https://openalex.org/{w}", title=w, details={})
            for w in work_ids
        ]

    def _api_returns(self, raw_results: list[dict], merged_ids=None):
        meta = {"count": len(raw_results)}
        if merged_ids is not None:
            meta["merged_ids"] = merged_ids
        mock_http = MagicMock()
        mock_http.get.return_value.json.return_value = {
            "meta": meta,
            "results": raw_results,
        }
        mock_http.get.return_value.raise_for_status = lambda: None
        self.mock_session.return_value = mock_http

    def _by_url(self, result: list[WrapperRetrieveDocument]) -> dict:
        urls = [w.document.url for w in result]
        self.assertEqual(
            len(urls), len(set(urls)), "a document got more than one result"
        )
        return {w.document.url: w for w in result}


class TestOpenAlexCollectorSubBatchIsolation(OpenAlexRunTestCase):
    """
    One problematic work in an OpenAlex response must only affect its own document,
    never the other documents of the same sub batch.
    """

    def test_unrequested_work_does_not_fail_the_sub_batch(self):
        # W2 is requested, OpenAlex answers with W999 instead
        docs = self._docs("W1", "W2", "W3")
        self._api_returns(
            [
                build_raw_result("https://openalex.org/W999"),
                build_raw_result("https://openalex.org/W1"),
                build_raw_result("https://openalex.org/W3"),
            ]
        )

        result = self._by_url(self.collector.run(docs))

        self.assertEqual(len(result), 3)
        self.assertIsNone(result["https://openalex.org/W1"].error_info)
        self.assertIsNone(result["https://openalex.org/W3"].error_info)
        self.assertIn("not returned", result["https://openalex.org/W2"].error_info)
        self.assertNotIn("W999", result["https://openalex.org/W2"].error_info)

    def test_malformed_work_only_fails_its_own_document(self):
        docs = self._docs("W1", "W2")
        malformed = build_raw_result("https://openalex.org/W2")
        malformed["authorships"] = "not a list"
        self._api_returns([build_raw_result("https://openalex.org/W1"), malformed])

        result = self._by_url(self.collector.run(docs))

        self.assertEqual(len(result), 2)
        self.assertIsNone(result["https://openalex.org/W1"].error_info)
        self.assertIn("authorships", result["https://openalex.org/W2"].error_info)
        self.assertNotIn(
            "Error while trying to get contents from OpenAlex API",
            result["https://openalex.org/W2"].error_info,
        )

    def test_processing_error_only_fails_its_own_document(self):
        docs = self._docs("W1", "W2")
        self._api_returns(
            [
                build_raw_result("https://openalex.org/W1"),
                build_raw_result("https://openalex.org/W2"),
            ]
        )

        def update(wrapper):
            if wrapper.document.url.endswith("W1"):
                raise ValueError("boom")
            return wrapper.document

        self.mock_update.side_effect = update

        result = self._by_url(self.collector.run(docs))

        self.assertEqual(result["https://openalex.org/W1"].error_info, "boom")
        self.assertIsNone(result["https://openalex.org/W2"].error_info)

    def test_work_returned_twice_gives_one_result(self):
        docs = self._docs("W1")
        self._api_returns(
            [
                build_raw_result("https://openalex.org/W1"),
                build_raw_result("https://openalex.org/W1"),
            ]
        )

        result = self.collector.run(docs)

        self.assertEqual(len(result), 1)
        self.assertIsNone(result[0].error_info)
        self.assertEqual(self.mock_update.call_count, 1)

    def test_work_without_ids_is_ignored(self):
        docs = self._docs("W1")
        no_ids = build_raw_result("https://openalex.org/W1")
        no_ids.pop("ids")
        self._api_returns([no_ids])

        result = self.collector.run(docs)

        self.assertEqual(len(result), 1)
        self.assertIn("not returned", result[0].error_info)

    def test_work_with_malformed_ids_is_ignored(self):
        # Works with malformed ids are skipped, the other works are collected
        docs = self._docs("W1", "W2", "W3")
        ids_is_a_string = build_raw_result("https://openalex.org/W2")
        ids_is_a_string["ids"] = "https://openalex.org/W2"
        openalex_is_a_list = build_raw_result("https://openalex.org/W3")
        openalex_is_a_list["ids"]["openalex"] = ["https://openalex.org/W3"]
        self._api_returns(
            [
                ids_is_a_string,
                openalex_is_a_list,
                build_raw_result("https://openalex.org/W1"),
            ]
        )

        with self.assertLogs(
            "welearn_datastack.plugins.rest_requesters.open_alex", "WARNING"
        ) as logs:
            result = self._by_url(self.collector.run(docs))

        invalid_id_logs = [
            line for line in logs.output if "Work without a valid OpenAlex id" in line
        ]
        self.assertEqual(len(invalid_id_logs), 2)
        self.assertEqual(len(result), 3)
        self.assertIsNone(result["https://openalex.org/W1"].error_info)
        self.assertIn("not returned", result["https://openalex.org/W2"].error_info)
        self.assertIn("not returned", result["https://openalex.org/W3"].error_info)

    def test_malformed_envelope_fails_the_whole_sub_batch(self):
        # Nothing in the page can be trusted: every document of the sub batch gets the batch error
        docs = self._docs("W1", "W2")
        mock_http = MagicMock()
        mock_http.get.return_value.json.return_value = {"results": "not a list"}
        mock_http.get.return_value.raise_for_status = lambda: None
        self.mock_session.return_value = mock_http

        result = self._by_url(self.collector.run(docs))

        self.assertEqual(len(result), 2)
        for wrapper in result.values():
            self.assertIn(
                "Error while trying to get contents from OpenAlex API",
                wrapper.error_info,
            )
        self.mock_update.assert_not_called()

    def test_full_sub_batch_with_one_unrequested_work(self):
        # 50 requested works, one of them answered under another id: 49 succeed, 1 not returned
        work_ids = [f"W{i}" for i in range(1, 51)]
        docs = self._docs(*work_ids)
        raw = [build_raw_result(f"https://openalex.org/{w}") for w in work_ids[1:]]
        raw.insert(0, build_raw_result("https://openalex.org/W999"))
        self._api_returns(raw)

        result = self._by_url(self.collector.run(docs))

        self.assertEqual(len(result), 50)
        errors = {url: w.error_info for url, w in result.items() if w.error_info}
        self.assertEqual(list(errors), ["https://openalex.org/W1"])
        self.assertIn("not returned", errors["https://openalex.org/W1"])


def merged(old_work_id: str, new_work_id: str) -> dict:
    return {
        "id": f"https://openalex.org/{old_work_id}",
        "merge_into_id": f"https://openalex.org/{new_work_id}",
    }


class TestOpenAlexCollectorMergedIds(OpenAlexRunTestCase):
    """
    A requested work merged by OpenAlex into another one is answered under the new id
    """

    def test_merged_work_is_collected_under_its_original_url(self):
        docs = self._docs("W1", "W2")
        self._api_returns(
            [
                build_raw_result("https://openalex.org/W999"),
                build_raw_result("https://openalex.org/W2"),
            ],
            merged_ids=[merged("W1", "W999")],
        )

        result = self._by_url(self.collector.run(docs))

        self.assertEqual(len(result), 2)
        self.assertIsNone(result["https://openalex.org/W1"].error_info)
        self.assertIsNone(result["https://openalex.org/W2"].error_info)
        # The document keeps its URL but is built from the work it is merged into
        updated = {
            call.args[0].document.url: call.args[0].raw_data.ids.openalex
            for call in self.mock_update.call_args_list
        }
        self.assertEqual(
            updated["https://openalex.org/W1"], "https://openalex.org/W999"
        )

    def test_two_works_merged_into_the_same_one(self):
        docs = self._docs("W1", "W2")
        self._api_returns(
            [build_raw_result("https://openalex.org/W999")],
            merged_ids=[merged("W1", "W999"), merged("W2", "W999")],
        )

        result = self._by_url(self.collector.run(docs))

        self.assertEqual(len(result), 2)
        self.assertTrue(all(w.error_info is None for w in result.values()))
        # Each document gets its own copy of the work
        raw_data = [call.args[0].raw_data for call in self.mock_update.call_args_list]
        self.assertIsNot(raw_data[0], raw_data[1])

    def test_old_and_new_ids_both_requested(self):
        docs = self._docs("W1", "W999")
        self._api_returns(
            [build_raw_result("https://openalex.org/W999")],
            merged_ids=[merged("W1", "W999")],
        )

        result = self._by_url(self.collector.run(docs))

        self.assertEqual(len(result), 2)
        self.assertTrue(all(w.error_info is None for w in result.values()))

    def test_merged_id_not_requested_is_ignored(self):
        docs = self._docs("W1")
        self._api_returns(
            [build_raw_result("https://openalex.org/W1")],
            merged_ids=[merged("W5", "W1")],
        )

        result = self.collector.run(docs)

        self.assertEqual(len(result), 1)
        self.assertIsNone(result[0].error_info)
        self.assertEqual(self.mock_update.call_count, 1)

    def test_merged_work_error_only_fails_its_own_document(self):
        docs = self._docs("W1", "W2")
        malformed = build_raw_result("https://openalex.org/W999")
        malformed["authorships"] = "not a list"
        self._api_returns(
            [malformed, build_raw_result("https://openalex.org/W2")],
            merged_ids=[merged("W1", "W999")],
        )

        result = self._by_url(self.collector.run(docs))

        self.assertIn("authorships", result["https://openalex.org/W1"].error_info)
        self.assertIsNone(result["https://openalex.org/W2"].error_info)

    def test_invalid_merged_ids_are_dropped(self):
        docs = self._docs("W1", "W2")
        self._api_returns(
            [
                build_raw_result("https://openalex.org/W999"),
                build_raw_result("https://openalex.org/W2"),
            ],
            merged_ids=[{"id": "https://openalex.org/W7"}, merged("W1", "W999"), 42],
        )

        result = self._by_url(self.collector.run(docs))

        self.assertEqual(len(result), 2)
        self.assertTrue(all(w.error_info is None for w in result.values()))

    def test_merged_ids_not_a_list_is_ignored(self):
        docs = self._docs("W1")
        self._api_returns(
            [build_raw_result("https://openalex.org/W1")],
            merged_ids="not a list",
        )

        result = self.collector.run(docs)

        self.assertEqual(len(result), 1)
        self.assertIsNone(result[0].error_info)
