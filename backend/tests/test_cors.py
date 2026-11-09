"""The API answers cross-origin browser requests only from the configured frontend."""

from app import create_app


def _preflight(client, origin):
    return client.options(
        "/api/health",
        headers={"Origin": origin, "Access-Control-Request-Method": "DELETE"},
    )


def test_the_frontend_origin_is_allowed_and_any_other_site_is_not():
    client = create_app().test_client()

    allowed = _preflight(client, "http://localhost:3000")
    assert allowed.headers.get("Access-Control-Allow-Origin") == "http://localhost:3000"

    other = _preflight(client, "https://evil.example")
    assert "Access-Control-Allow-Origin" not in other.headers
