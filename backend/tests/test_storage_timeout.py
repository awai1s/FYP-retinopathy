from io import BytesIO

import pytest
from fastapi import HTTPException, UploadFile
from pymongo.errors import NetworkTimeout
from starlette.datastructures import Headers

import storage


def test_gridfs_network_timeout_is_retryable_http_error(monkeypatch):
    class TimedOutStorage:
        def put(self, *args, **kwargs):
            raise NetworkTimeout("simulated Atlas write timeout")

    monkeypatch.setattr(storage, "get_fs", lambda: TimedOutStorage())
    upload = UploadFile(
        file=BytesIO(b"%PDF-1.4\n% synthetic test document\n%%EOF"),
        filename="license.pdf",
        headers=Headers({"content-type": "application/pdf"}),
    )

    with pytest.raises(HTTPException) as error:
        storage.upload_file_to_gridfs(upload)

    assert error.value.status_code == 503
    assert "try uploading again" in error.value.detail.lower()