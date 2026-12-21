"""Tests for reading the published text from GitHub."""

from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from test_bible_candidates import add_run, catalog_path, registry
from test_github import REPOSITORY, GitHubMock, encode
from test_published_import import EDITED, RUN

from novel_translator.application.published_import import (
    ImportOutcome,
    ImportPublishedInput,
    ImportPublishedText,
)
from novel_translator.domain.errors import PublicationError
from novel_translator.infrastructure.github import GitHubSitePublisher
from novel_translator.infrastructure.published_sources import (
    GitHubPublishedSource,
)
from novel_translator.infrastructure.workspace import Workspace
from novel_translator.web.app import create_app

HEAD = "c0ffee" + "0" * 34
CONTENTS = f"/repos/{REPOSITORY}/contents/src/content/novels/novel"


def published(body: str) -> dict[str, str]:
    """Return a Contents API file payload for one exported chapter."""
    text = f'---\nchapterTitle: "T"\n---\n\n{body}\n'
    return {"type": "file", "content": encode(text)}


def staged_site() -> GitHubMock:
    """Stage the default branch head and chapter 1; chapter 2 is absent."""
    mock = GitHubMock()
    mock.stage("GET", f"/repos/{REPOSITORY}", 200, {"default_branch": "main"})
    mock.stage(
        "GET",
        f"/repos/{REPOSITORY}/branches/main",
        200,
        {"commit": {"sha": HEAD}},
    )
    mock.stage("GET", f"{CONTENTS}/001.md", 200, published(EDITED))
    return mock


def run_import(workspace: Workspace, mock: GitHubMock):  # noqa: ANN201
    """Import the test novel through a mocked GitHub."""
    catalog = registry(workspace.storage.root)
    github = GitHubSitePublisher(
        "token", transport=httpx.MockTransport(mock.handler)
    )
    source = GitHubPublishedSource(catalog, github)
    return ImportPublishedText(catalog, workspace, source).execute(
        ImportPublishedInput("novel")
    )


def test_import_reads_every_file_at_one_pinned_commit(tmp_path: Path) -> None:
    """Content and note share the head commit; only GET is ever sent."""
    workspace = Workspace(tmp_path / "ws")
    add_run(workspace, RUN, 1)
    add_run(workspace, "b" * 32, 2)
    mock = staged_site()

    result = run_import(workspace, mock)

    assert [(c.chapter, c.outcome) for c in result.chapters] == [
        (1, ImportOutcome.IMPORTED)
    ]
    assert [(i.chapter, i.reason) for i in result.issues] == [
        (2, f"Not published at {REPOSITORY}/src/content/novels/novel/002.md.")
    ]
    record = workspace.revisions.revision_records(RUN)[-1]
    assert record.note == f"Imported from novels-site at {HEAD[:12]}"
    assert {r.method for r in mock.requests} == {"GET"}
    refs = {
        r.url.params.get("ref")
        for r in mock.requests
        if r.url.path.startswith(CONTENTS)
    }
    assert refs == {HEAD}


def test_github_failure_is_an_expected_error(tmp_path: Path) -> None:
    """A rejected head lookup fails as a publication error, not a crash."""
    workspace = Workspace(tmp_path / "ws")
    add_run(workspace, RUN, 1)
    mock = GitHubMock()
    mock.stage("GET", f"/repos/{REPOSITORY}", 503, {})

    with pytest.raises(PublicationError, match="503"):
        run_import(workspace, mock)


def test_no_approved_chapter_needs_no_request(tmp_path: Path) -> None:
    """Without approved runs GitHub is never called."""
    mock = staged_site()

    result = run_import(Workspace(tmp_path / "ws"), mock)

    assert result.chapters == ()
    assert mock.requests == []


def test_token_alone_enables_the_panel(tmp_path: Path) -> None:
    """A host without checkout compares through GitHub when it has a token."""
    workspace = Workspace(tmp_path / "ws")
    add_run(workspace, RUN, 1)
    database = f"sqlite:///{(tmp_path / 'web.sqlite').as_posix()}"
    app = create_app(
        catalog_path(tmp_path),
        workspace.storage.root,
        database,
        github_token="token",
    )

    page = TestClient(app).get("/novels/novel/chapters/1")

    assert 'hx-get="/novels/novel/chapters/1/published"' in page.text
    assert "Server-side export is disabled" in page.text
