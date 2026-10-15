"""Tests for Zep Cloud client and graph utilities using Pytest and real environment configuration."""

import threading
from unittest.mock import MagicMock
import warnings
warnings.filterwarnings("ignore", category=DeprecationWarning, module="zep_cloud.*")
warnings.filterwarnings("ignore", message=".*invalid escape sequence.*", category=DeprecationWarning)

import httpx
import pytest
from zep_cloud.client import Zep
from zep_cloud.core.api_error import ApiError as ZepApiError

from app.config import Config
from app.utils import zep_client


@pytest.fixture(autouse=True)
def clean_zep_cache():
    """Ensure Zep client singleton cache is clean before and after each test."""
    zep_client.clear_zep_client_cache()
    yield
    zep_client.clear_zep_client_cache()


def test_zep_client_initialization_with_real_env():
    """Verify get_zep_client successfully initializes using real Config.ZEP_API_KEY from .env."""
    assert Config.ZEP_API_KEY is not None and len(Config.ZEP_API_KEY) > 0

    client = zep_client.get_zep_client()
    assert isinstance(client, Zep)

    # Calling again returns the cached singleton client instance
    cached_client = zep_client.get_zep_client()
    assert client is cached_client


def test_zep_client_missing_api_key(monkeypatch):
    """Verify get_zep_client raises ValueError when Config.ZEP_API_KEY is missing."""
    monkeypatch.setattr(Config, "ZEP_API_KEY", "")
    with pytest.raises(ValueError, match="ZEP_API_KEY is not configured"):
        zep_client.get_zep_client(api_key="")


def test_zep_client_unsupported_api_url_env(monkeypatch):
    """Verify get_zep_client rejects ZEP_API_URL override to prevent non-cloud misconfiguration."""
    monkeypatch.setenv("ZEP_API_URL", "http://unsupported-host")
    with pytest.raises(ValueError, match="ZEP_API_URL is unsupported"):
        zep_client.get_zep_client()


@pytest.mark.parametrize("invalid_timeout", [0, -1.5])
def test_zep_client_invalid_timeout(invalid_timeout):
    """Verify non-positive timeout values are rejected."""
    with pytest.raises(ValueError, match="Zep request timeout must be greater than 0"):
        zep_client.get_zep_client(timeout=invalid_timeout)


@pytest.mark.parametrize(
    "raw_query,expected",
    [
        ("  Software Safety  ", "Software Safety"),
        ("NASA SWE-109 SRS", "NASA SWE-109 SRS"),
    ],
)
def test_zep_search_query_normalization(raw_query, expected):
    """Verify search queries are stripped correctly."""
    assert zep_client.normalize_zep_search_query(raw_query) == expected


def test_zep_search_query_length_capping():
    """Verify overly long queries are capped at MAX_ZEP_SEARCH_QUERY_CHARS."""
    long_query = "A" * 500
    assert len(zep_client.normalize_zep_search_query(long_query)) == zep_client.MAX_ZEP_SEARCH_QUERY_CHARS


@pytest.mark.parametrize(
    "invalid_query,expected_error",
    [
        ("   ", "query must not be empty"),
        (123, "query must be a string"),
        (None, "query must be a string"),
    ],
)
def test_zep_search_query_invalid(invalid_query, expected_error):
    """Verify invalid search queries raise ValueError."""
    with pytest.raises(ValueError, match=expected_error):
        zep_client.normalize_zep_search_query(invalid_query)


@pytest.mark.parametrize(
    "input_limit,expected",
    [
        (10, 10),
        (200, zep_client.MAX_ZEP_SEARCH_RESULTS),
    ],
)
def test_zep_search_limit_normalization(input_limit, expected):
    """Verify limit values are clamped to max allowed results."""
    assert zep_client.normalize_zep_search_limit(input_limit) == expected


def test_zep_search_limit_invalid():
    """Verify non-positive limits raise ValueError."""
    with pytest.raises(ValueError, match="limit must be at least 1"):
        zep_client.normalize_zep_search_limit(0)


def test_zep_search_limit_non_integer():
    """Verify non-integer limits raise ValueError."""
    with pytest.raises(ValueError, match="Zep search limit must be an integer"):
        zep_client.normalize_zep_search_limit("abc")


@pytest.mark.parametrize(
    "error,is_retryable",
    [
        (httpx.ConnectTimeout("timeout"), True),
        (ConnectionError("network down"), True),
        (ZepApiError(status_code=429, body="rate limit"), True),
        (ZepApiError(status_code=503, body="unavailable"), True),
        (ZepApiError(status_code=400, body="bad request"), False),
        (ZepApiError(status_code=404, body="not found"), False),
    ],
)
def test_zep_retryable_error_detection(error, is_retryable):
    """Verify retryable network and server errors are accurately identified using parametrize."""
    assert zep_client.is_retryable_zep_error(error) is is_retryable


def test_retry_after_seconds_parsing():
    """Verify extraction of retry-after seconds from error headers."""
    assert zep_client._retry_after_seconds(Exception("generic")) is None

    err_no_headers = ZepApiError(status_code=429, body="rate limited")
    assert zep_client._retry_after_seconds(err_no_headers) is None

    err_with_header = ZepApiError(status_code=429, body="rate limited", headers={"Retry-After": "4.5"})
    assert zep_client._retry_after_seconds(err_with_header) == 4.5

    err_invalid_header = ZepApiError(status_code=429, body="rate limited", headers={"retry-after": "not-a-number"})
    assert zep_client._retry_after_seconds(err_invalid_header) is None


def test_call_zep_read_with_retry_success_after_failure():
    """Verify call_zep_read_with_retry retries on retryable errors and succeeds when next attempt works."""
    attempts = 0
    sleeps = []

    def mock_op():
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise httpx.ConnectTimeout("timeout")
        return "success"

    result = zep_client.call_zep_read_with_retry(
        mock_op,
        operation_name="test_op",
        max_attempts=3,
        initial_delay=1.0,
        sleep=sleeps.append,
    )
    assert result == "success"
    assert attempts == 2
    assert len(sleeps) == 1
    assert sleeps[0] == 1.0


def test_call_zep_read_with_retry_exceeds_max_attempts():
    """Verify call_zep_read_with_retry raises error once max_attempts are exhausted."""
    sleeps = []

    def fail_op():
        raise httpx.ConnectTimeout("persistent timeout")

    with pytest.raises(httpx.ConnectTimeout):
        zep_client.call_zep_read_with_retry(
            fail_op,
            operation_name="fail_op",
            max_attempts=2,
            sleep=sleeps.append,
        )
    assert len(sleeps) == 1


def test_call_zep_read_with_retry_non_retryable_error():
    """Verify non-retryable error fails immediately without retrying."""
    attempts = 0

    def bad_request_op():
        nonlocal attempts
        attempts += 1
        raise ZepApiError(status_code=400, body="Bad request")

    with pytest.raises(ZepApiError):
        zep_client.call_zep_read_with_retry(
            bad_request_op,
            operation_name="bad_request",
            max_attempts=3,
        )
    assert attempts == 1


def test_call_zep_read_with_retry_invalid_max_attempts():
    """Verify max_attempts < 1 raises ValueError."""
    with pytest.raises(ValueError, match="max_attempts must be at least 1"):
        zep_client.call_zep_read_with_retry(lambda: None, operation_name="noop", max_attempts=0)


def test_graph_lifecycle_lock_and_reader_leases():
    """Verify graph lifecycle locks and active reader tracking."""
    lock = zep_client.graph_lifecycle_lock("graph-srs-001")
    assert isinstance(lock, type(threading.RLock()))

    # Register reader lease
    zep_client.register_graph_reader("graph-srs-001", "worker-1")
    assert "worker-1" in zep_client.get_graph_readers("graph-srs-001")

    # Unregister reader lease
    zep_client.unregister_graph_reader("graph-srs-001", "worker-1")
    assert "worker-1" not in zep_client.get_graph_readers("graph-srs-001")


def test_graph_lifecycle_lock_invalid_inputs():
    """Verify lifecycle lock and reader functions validate arguments."""
    with pytest.raises(ValueError, match="graph_id is required for lifecycle locking"):
        zep_client.graph_lifecycle_lock("")

    with pytest.raises(ValueError, match="reader_id is required"):
        zep_client.register_graph_reader("graph-001", "")


def test_fetch_all_validation():
    """Verify _fetch_all validates page_size and max_items boundaries."""
    with pytest.raises(ValueError, match="page_size must be between 1 and 100"):
        zep_client._fetch_all(lambda *a, **k: None, "g1", item_name="nodes", page_size=0, max_items=10, max_retries=1, retry_delay=1.0)

    with pytest.raises(ValueError, match="max_items must be at least 1 when provided"):
        zep_client._fetch_all(lambda *a, **k: None, "g1", item_name="nodes", page_size=10, max_items=0, max_retries=1, retry_delay=1.0)


def test_fetch_all_pagination_and_infinite_loop_guard():
    """Verify pagination advances cursor and raises RuntimeError if cursor does not advance."""
    call_count = 0

    def mock_api_call(graph_id, **kwargs):
        nonlocal call_count
        call_count += 1
        resp = MagicMock()
        resp.data = [{"id": f"node_{call_count}"}]
        # Repeat the same cursor to test infinite loop protection
        resp.headers = {"zep-next-cursor": "static-cursor-abc"}
        return resp

    with pytest.raises(RuntimeError, match="pagination cursor did not advance"):
        zep_client._fetch_all(
            mock_api_call,
            "graph-001",
            item_name="nodes",
            page_size=10,
            max_items=None,
            max_retries=1,
            retry_delay=0.1,
        )
