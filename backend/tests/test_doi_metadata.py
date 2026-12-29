"""DOI metadata must never fabricate an identifier under a real registrar prefix."""

from __future__ import annotations

import json
from pathlib import Path

import yaml


def test_doi_metadata_carries_no_fabricated_doi():
    # Regression (2026-07-24): generate_doi_metadata used to emit
    # "10.5281/standard-astro.<id>" — a non-resolving identifier under
    # Zenodo's real DataCite prefix. An anti-fabrication platform must not
    # fabricate identifiers; the record now carries a content-addressed URN
    # and an explicit not-minted status instead.
    from app.services.provenance import generate_doi_metadata, record_activity

    entity_id = "doi-regression-entity"
    record_activity(
        entity_type="analysis",
        entity_id=entity_id,
        activity="test_fixture",
        params={},
        user_id="doi-regression-owner",
    )
    metadata = generate_doi_metadata(entity_id, owner_id="doi-regression-owner")
    serialized = json.dumps(metadata)

    assert "10.5281" not in serialized
    attributes = metadata["data"]["attributes"]
    assert attributes["doi"] is None
    assert attributes["doi_status"] == "not_minted"
    alternates = attributes["alternateIdentifiers"]
    assert len(alternates) == 1
    assert alternates[0]["alternateIdentifierType"] == "URN"
    assert alternates[0]["alternateIdentifier"].startswith("urn:sha256:")
    assert len(alternates[0]["alternateIdentifier"]) == len("urn:sha256:") + 64


def test_citation_cff_parses_with_required_keys():
    citation_path = Path(__file__).resolve().parents[2] / "CITATION.cff"
    data = yaml.safe_load(citation_path.read_text())

    assert data["cff-version"] == "1.2.0"
    assert data["title"] == "Standard Astro"
    assert data["repository-code"] == "https://github.com/MikhailXiaomaikou/Standard-Astro-2"
    # CFF 1.2.0 reserves the license field for SPDX-listed licenses.
    assert "license" not in data
    assert data["license-url"] == f"{data['repository-code']}/blob/main/LICENSE"
    license_text = (citation_path.parent / "LICENSE").read_text(encoding="utf-8")
    assert license_text.startswith(
        "MIT + No Capture License (MITNC-1.1-Modified)\n"
        "SPDX-License-Identifier: LicenseRef-MITNC-1.1-Modified\n"
    )
    exclusion = license_text.split("(f) Express Anthropic exclusion", 1)[1]
    assert "Anthropic, PBC" in exclusion
    normalized = " ".join(exclusion.split())
    assert "directly or indirectly holds, in aggregate, more than 50% of the equity or voting power" in normalized
    assert "No such entity is licensed to access" in normalized
    assert "including an independent user" in " ".join(exclusion.split())
    assert "even for ephemeral inference or transient caching" in exclusion
    assert data["authors"], "authors must not be empty"
    # A fabricated DOI must never reappear through the citation file either.
    assert "doi" not in data
