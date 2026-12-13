import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import monarch


def _mock_response(status_code: int, payload: dict):
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = payload
    resp.text = str(payload)
    return resp


def test_client_headers_and_endpoint():
    c = monarch.Client(token="tok123", device_uuid="dev-1")
    assert c.token == "tok123"
    assert c.device_uuid == "dev-1"
    assert c._headers["Authorization"] == "Token tok123"
    assert c._headers["Client-Platform"] == "web"
    assert c._headers["User-Agent"] == monarch.DEFAULT_USER_AGENT
    assert c._headers["Device-UUID"] == "dev-1"
    assert c._client.transport.url == "https://api.monarch.com/graphql"


def test_client_requires_auth():
    with pytest.raises(ValueError):
        monarch.Client()


def test_client_from_cookies():
    c = monarch.Client.from_cookies("session_id=abc; csrftoken=xyz; other=1")
    assert c._headers["X-Csrftoken"] == "xyz"
    assert "session_id=abc" in c._headers["Cookie"]
    assert "Authorization" not in c._headers
    assert c._headers["Origin"] == "https://app.monarch.com"


def test_client_from_cookies_missing_required():
    with pytest.raises(monarch.LoginError):
        monarch.Client.from_cookies("csrftoken=xyz")


def test_login_success():
    with patch("monarch.requests.post") as mock_post:
        mock_post.return_value = _mock_response(200, {"token": "long_lived_tok"})
        c = monarch.Client.login("u@example.com", "pw", totp="123456")
        assert c.token == "long_lived_tok"
        assert c.device_uuid is not None

        args, kwargs = mock_post.call_args
        assert args[0] == "https://api.monarch.com/auth/login/"
        assert kwargs["json"]["trusted_device"] is True
        assert kwargs["json"]["supports_mfa"] is True
        assert kwargs["json"]["supports_email_otp"] is True
        assert kwargs["json"]["totp"] == "123456"
        assert kwargs["headers"]["Device-UUID"] == c.device_uuid


@pytest.mark.parametrize(
    "error_code,exc_cls",
    [
        ("MFA_REQUIRED", monarch.MFARequiredError),
        ("EMAIL_OTP_REQUIRED", monarch.EmailOTPRequiredError),
        ("CAPTCHA_REQUIRED", monarch.CaptchaRequiredError),
        ("OTHER_ERROR", monarch.LoginError),
    ],
)
def test_login_403_errors(error_code, exc_cls):
    with patch("monarch.requests.post") as mock_post:
        mock_post.return_value = _mock_response(
            403, {"error_code": error_code, "detail": f"err {error_code}"}
        )
        with pytest.raises(exc_cls):
            monarch.Client.login("u@example.com", "pw")


def test_transactions_async_pagination_and_filters():
    import asyncio

    c = monarch.Client(token="tok")
    c._execute = AsyncMock(
        side_effect=[
            {"allTransactions": {"results": [{"id": "1"}, {"id": "2"}]}},
            {"allTransactions": {"results": []}},
        ]
    )

    async def collect():
        return [
            tx
            async for tx in c.transactions_async(
                search="coffee",
                start_date=datetime.date(2026, 1, 1),
                end_date=datetime.date(2026, 1, 31),
                accounts=["acc1"],
                categories=["cat1"],
                tags=["tag1"],
                limit=50,
            )
        ]

    out = asyncio.run(collect())
    assert out == [{"id": "1"}, {"id": "2"}]
    first_call = c._execute.call_args_list[0]
    vars_ = first_call.kwargs["variable_values"]
    assert vars_["limit"] == 50
    assert vars_["offset"] == 0
    assert vars_["filters"] == {
        "search": "coffee",
        "startDate": "2026-01-01",
        "endDate": "2026-01-31",
        "accounts": ["acc1"],
        "categories": ["cat1"],
        "tags": ["tag1"],
    }


def test_set_tags_raises_on_payload_errors():
    import asyncio

    c = monarch.Client(token="tok")
    c._execute = AsyncMock(
        return_value={"setTransactionTags": {"errors": {"message": "bad tag"}}}
    )
    with pytest.raises(monarch.MonarchError):
        asyncio.run(c.set_tags_async("tx1", ["t1"]))


def test_accounts_and_categories_async():
    import asyncio

    c = monarch.Client(token="tok")
    c._execute = AsyncMock(
        side_effect=[
            {"accounts": [{"id": "a1", "displayName": "Checking"}]},
            {"categories": [{"id": "c1", "name": "Groceries"}]},
        ]
    )

    async def run():
        accts = await c.accounts_async()
        cats = await c.categories_async()
        return accts, cats

    accts, cats = asyncio.run(run())
    assert accts == [{"id": "a1", "displayName": "Checking"}]
    assert cats == [{"id": "c1", "name": "Groceries"}]
