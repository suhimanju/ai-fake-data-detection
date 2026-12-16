"""
Test settings. Back-ends can be switched with environment variables, for example:

  AIVD_DB_BACKEND=mongodb AIVD_MONGODB_URL=mongomock://   -> in-memory MongoDB (pip install mongomock)
  AIVD_STORAGE_BACKEND=s3 AIVD_TEST_MOTO=1                 -> in-memory S3 (pip install "moto[s3]")
"""
import os

import pytest


@pytest.fixture(scope="session", autouse=True)
def fake_s3():
    if os.environ.get("AIVD_STORAGE_BACKEND") == "s3" and os.environ.get("AIVD_TEST_MOTO") == "1":
        os.environ.setdefault("AWS_ACCESS_KEY_ID", "test")
        os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "test")
        os.environ.setdefault("AIVD_S3_BUCKET", "aivd-test")
        os.environ.setdefault("AIVD_S3_REGION", "us-east-1")
        from moto import mock_aws
        with mock_aws():
            import boto3
            boto3.client("s3", region_name="us-east-1").create_bucket(Bucket=os.environ["AIVD_S3_BUCKET"])
            yield
    else:
        yield
