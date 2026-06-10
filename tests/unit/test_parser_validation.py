"""Unit test: test_parser_validation"""

import uuid

from app.services.parsing.validation import validate_parser_output

CONTRACT = uuid.UUID("11111111-1111-4111-8111-111111111111")
VERSION = uuid.UUID("22222222-2222-4222-8222-222222222222")


def test_parser_validation():
    class El:
        id = uuid.uuid4()

    el = El()
    passed = validate_parser_output(
        markdown="# Title\n\nBody text here.",
        normalized={"blocks": [{"type": "paragraph", "text": "Body text here."}]},
        elements=[el],
        chunks=[
            {
                "id": str(uuid.uuid4()),
                "contract_id": str(CONTRACT),
                "document_version_id": str(VERSION),
                "element_id": str(el.id),
                "text": "Body text here.",
            }
        ],
        contract_id=CONTRACT,
        document_version_id=VERSION,
    )
    assert passed.passed

    failed = validate_parser_output(
        markdown="",
        normalized={"blocks": []},
        elements=[],
        chunks=[],
        contract_id=CONTRACT,
        document_version_id=VERSION,
    )
    assert not failed.passed
    assert any(e.code == "missing_chunks" for e in failed.errors)
