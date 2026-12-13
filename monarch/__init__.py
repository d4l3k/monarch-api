import datetime
import uuid
import warnings
from typing import Any, AsyncIterator, Dict, List, Optional, Union

import gql
import requests
from gql.transport.aiohttp import AIOHTTPTransport

BASE_URL = "https://api.monarch.com"
APP_URL = "https://app.monarch.com"
GRAPHQL_URL = f"{BASE_URL}/graphql"
LOGIN_URL = f"{BASE_URL}/auth/login/"
EXTEND_TOKEN_URL = f"{BASE_URL}/auth/extend-token/"
DEFAULT_USER_AGENT = "monarch-api (https://github.com/d4l3k/monarch-api)"

_REQUIRED_COOKIES = ("session_id", "csrftoken")


class MonarchError(Exception):
    """Base exception for Monarch API errors."""


class LoginError(MonarchError):
    """Raised when login fails."""


class MFARequiredError(LoginError):
    """Raised when a TOTP/MFA code is required to complete login."""


class EmailOTPRequiredError(LoginError):
    """Raised when an email one-time passcode is required to complete login."""


class CaptchaRequiredError(LoginError):
    """Raised when Monarch requires a CAPTCHA challenge (use cookie auth instead)."""


_TRANSACTIONS_QUERY = gql.gql(
    """
query GetTransactionsList($offset: Int, $limit: Int, $filters: TransactionFilterInput, $orderBy: TransactionOrdering) {
    allTransactions(filters: $filters) {
        totalCount
        results(offset: $offset, limit: $limit, orderBy: $orderBy) {
            id
            ...TransactionsListFields
            __typename
        }
        __typename
    }
    transactionRules {
        id
        __typename
    }
}
fragment TransactionsListFields on Transaction {
    id
    ...TransactionOverviewFields
    __typename
}
fragment TransactionOverviewFields on Transaction {
    id
    amount
    pending
    date
    hideFromReports
    plaidName
    notes
    isRecurring
    reviewStatus
    attachments {
        id
        __typename
    }
    isSplitTransaction
    account {
        id
        displayName
        __typename
    }
    category {
        id
        name
        icon
        __typename
    }
    merchant {
        name
        id
        transactionsCount
        __typename
    }
    tags {
        id
        name
        color
        order
        __typename
    }
    __typename
}
"""
)

_TAGS_QUERY = gql.gql(
    """
query GetHouseholdTransactionTags($search: String, $limit: Int, $bulkParams: BulkTransactionDataParams) {
    householdTransactionTags(search: $search, limit: $limit, bulkParams: $bulkParams) {
        id
        name
        color
        order
        transactionCount
        __typename
    }
}
"""
)

_ACCOUNTS_QUERY = gql.gql(
    """
query GetAccounts {
    accounts {
        id
        displayName
        syncDisabled
        deactivatedAt
        isHidden
        isAsset
        mask
        currentBalance
        displayBalance
        includeInNetWorth
        updatedAt
        type {
            name
            display
            __typename
        }
        subtype {
            name
            display
            __typename
        }
        institution {
            id
            name
            __typename
        }
        __typename
    }
}
"""
)

_CATEGORIES_QUERY = gql.gql(
    """
query GetCategories {
    categories {
        id
        name
        icon
        order
        isSystemCategory
        isDisabled
        group {
            id
            name
            type
            __typename
        }
        __typename
    }
}
"""
)

_SET_TAGS_MUTATION = gql.gql(
    """
mutation SetTransactionTags($input: SetTransactionTagsInput!) {
    setTransactionTags(input: $input) {
        errors {
            ...PayloadErrorFields
            __typename
        }
        transaction {
            id
            tags {
                id
                __typename
            }
            __typename
        }
        __typename
    }
}
fragment PayloadErrorFields on PayloadError {
    fieldErrors {
        field
        messages
        __typename
    }
    message
    code
    __typename
}
"""
)

_UPDATE_TRANSACTION_MUTATION = gql.gql(
    """
mutation TransactionDrawerUpdateTransaction($input: UpdateTransactionMutationInput!) {
    updateTransaction(input: $input) {
        transaction {
            id
            amount
            pending
            date
            hideFromReports
            needsReview
            reviewedAt
            plaidName
            notes
            isRecurring
            category {
                id
                __typename
            }
            merchant {
                id
                name
                __typename
            }
            __typename
        }
        errors {
            ...PayloadErrorFields
            __typename
        }
        __typename
    }
}
fragment PayloadErrorFields on PayloadError {
    fieldErrors {
        field
        messages
        __typename
    }
    message
    code
    __typename
}
"""
)


def _parse_cookie_string(cookie_string: str) -> Dict[str, str]:
    cookies: Dict[str, str] = {}
    for pair in cookie_string.split(";"):
        pair = pair.strip()
        if "=" not in pair:
            continue
        key, _, value = pair.partition("=")
        cookies[key.strip()] = value.strip()
    return cookies


class Client:
    def __init__(
        self,
        token: Optional[str] = None,
        *,
        cookies: Optional[Dict[str, str]] = None,
        device_uuid: Optional[str] = None,
        base_url: str = BASE_URL,
        user_agent: str = DEFAULT_USER_AGENT,
    ) -> None:
        if not token and not cookies:
            raise ValueError("Either token or cookies must be provided.")

        self._token = token
        self._cookies = dict(cookies) if cookies is not None else None
        self._device_uuid = device_uuid
        self._base_url = base_url.rstrip("/")

        # Cloudflare blocks aiohttp's default Python/aiohttp User-Agent with 403.
        self._headers: Dict[str, str] = {
            "Accept": "application/json",
            "Client-Platform": "web",
            "User-Agent": user_agent,
        }
        if device_uuid:
            self._headers["Device-UUID"] = device_uuid

        if cookies is not None:
            missing = [k for k in _REQUIRED_COOKIES if k not in cookies]
            if missing:
                raise LoginError(
                    f"Missing required cookies: {', '.join(missing)}. "
                    "Provide both session_id and csrftoken from app.monarch.com."
                )
            self._headers["Cookie"] = "; ".join(
                f"{k}={v}" for k, v in cookies.items()
            )
            self._headers["X-Csrftoken"] = cookies["csrftoken"]
            self._headers["Origin"] = APP_URL
            self._headers["Referer"] = f"{APP_URL}/"
            self._headers["monarch-client"] = "web"
        elif token:
            self._headers["Authorization"] = f"Token {token}"

        transport = AIOHTTPTransport(
            url=f"{self._base_url}/graphql",
            headers=self._headers,
        )
        self._client = gql.Client(
            transport=transport, fetch_schema_from_transport=False
        )

    @property
    def token(self) -> Optional[str]:
        return self._token

    @property
    def device_uuid(self) -> Optional[str]:
        return self._device_uuid

    @classmethod
    def from_cookies(
        cls,
        cookies: Union[str, Dict[str, str]],
        *,
        device_uuid: Optional[str] = None,
        base_url: str = BASE_URL,
        user_agent: str = DEFAULT_USER_AGENT,
    ) -> "Client":
        """Create a client authenticated with browser cookies (session_id + csrftoken)."""
        parsed = (
            _parse_cookie_string(cookies)
            if isinstance(cookies, str)
            else dict(cookies)
        )
        return cls(
            cookies=parsed,
            device_uuid=device_uuid,
            base_url=base_url,
            user_agent=user_agent,
        )

    @classmethod
    def login(
        cls,
        username: str,
        password: str,
        totp: Optional[str] = None,
        *,
        email_otp: Optional[str] = None,
        trusted_device: bool = True,
        device_uuid: Optional[str] = None,
        base_url: str = BASE_URL,
        user_agent: str = DEFAULT_USER_AGENT,
        timeout: int = 30,
    ) -> "Client":
        dev_uuid = device_uuid or str(uuid.uuid4())
        headers = {
            "Accept": "application/json",
            "Client-Platform": "web",
            "Content-Type": "application/json",
            "Device-UUID": dev_uuid,
            "Origin": APP_URL,
            "Referer": f"{APP_URL}/",
            "User-Agent": user_agent,
        }
        body: Dict[str, Any] = {
            "username": username,
            "password": password,
            "trusted_device": trusted_device,
            "supports_mfa": True,
            "supports_email_otp": True,
        }
        if totp is not None:
            body["totp"] = totp
        if email_otp is not None:
            body["email_otp"] = email_otp

        login_url = f"{base_url.rstrip('/')}/auth/login/"
        r = requests.post(login_url, headers=headers, json=body, timeout=timeout)

        if r.status_code == 403:
            try:
                err = r.json()
            except ValueError:
                err = {}
            code = err.get("error_code")
            detail = err.get("detail") or f"HTTP 403 from {login_url}"
            if code == "CAPTCHA_REQUIRED":
                raise CaptchaRequiredError(detail)
            if code == "EMAIL_OTP_REQUIRED":
                raise EmailOTPRequiredError(detail)
            if code == "MFA_REQUIRED" or "mfa" in detail.lower():
                raise MFARequiredError(detail)
            raise LoginError(detail)

        if r.status_code != 200:
            try:
                err = r.json()
                detail = err.get("detail") or err.get("error_code") or r.text
            except ValueError:
                detail = r.text
            raise LoginError(f"Login failed (HTTP {r.status_code}): {detail}")

        resp = r.json()
        token = resp.get("token")
        if not token:
            raise LoginError("Login succeeded but no token was returned.")
        return cls(
            token=token,
            device_uuid=dev_uuid,
            base_url=base_url,
            user_agent=user_agent,
        )

    async def _execute(
        self, query: Any, variable_values: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        if hasattr(gql, "GraphQLRequest"):
            req = gql.GraphQLRequest(query, variable_values=variable_values)
            return await self._client.execute_async(req)
        return await self._client.execute_async(
            query, variable_values=variable_values
        )

    async def transactions_async(
        self,
        search: str = "",
        start_date: Optional[datetime.date] = None,
        end_date: Optional[datetime.date] = None,
        categories: Optional[List[str]] = None,
        accounts: Optional[List[str]] = None,
        tags: Optional[List[str]] = None,
        limit: int = 100,
    ) -> AsyncIterator[Dict[str, Any]]:
        """
        Yields all matching transactions, paginating automatically.
        """
        filters: Dict[str, Any] = {
            "search": search,
            "categories": list(categories) if categories else [],
            "accounts": list(accounts) if accounts else [],
            "tags": list(tags) if tags else [],
        }
        if start_date is not None:
            filters["startDate"] = start_date.isoformat()
        if end_date is not None:
            filters["endDate"] = end_date.isoformat()

        offset = 0
        while True:
            result = await self._execute(
                _TRANSACTIONS_QUERY,
                variable_values={
                    "limit": limit,
                    "orderBy": "date",
                    "filters": filters,
                    "offset": offset,
                },
            )
            results = result["allTransactions"]["results"]
            if len(results) == 0:
                break
            offset += len(results)
            for item in results:
                yield item

    async def accounts_async(self) -> List[Dict[str, Any]]:
        """
        Returns all accounts in the household.
        """
        result = await self._execute(_ACCOUNTS_QUERY)
        return result["accounts"]

    async def categories_async(self) -> List[Dict[str, Any]]:
        """
        Returns all transaction categories.
        """
        result = await self._execute(_CATEGORIES_QUERY)
        return result["categories"]

    async def tags_async(
        self, search: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """
        Returns the tags and their IDs.
        """
        result = await self._execute(
            _TAGS_QUERY, variable_values={"search": search}
        )
        return result["householdTransactionTags"]

    async def set_tags_async(
        self, transaction_id: str, tag_ids: List[str]
    ) -> None:
        """
        Sets the entire list of tags on the transaction. Overwrites any existing
        tags. Pass empty list to clear all tags.
        """
        result = await self._execute(
            _SET_TAGS_MUTATION,
            variable_values={
                "input": {"transactionId": transaction_id, "tagIds": tag_ids}
            },
        )
        errors = (result.get("setTransactionTags") or {}).get("errors")
        if errors:
            raise MonarchError(f"Failed to set transaction tags: {errors}")

    def extend_token(self) -> None:
        """
        Extends the token expiration.

        Deprecated: Monarch now issues long-lived session tokens when logging in
        with trusted_device=True (the default), and /auth/extend-token/ returns
        HTTP 400 for modern sessions.
        """
        warnings.warn(
            "extend_token() is deprecated; login(trusted_device=True) returns "
            "a long-lived session token.",
            DeprecationWarning,
            stacklevel=2,
        )
        r = requests.post(
            f"{self._base_url}/auth/extend-token/",
            headers=self._headers,
            timeout=30,
        )
        r.raise_for_status()

    async def hide_transaction(self, id: str, value: bool = True) -> Dict[str, Any]:
        return await self._update_transaction({"id": id, "hideFromReports": value})

    async def update_transaction(self, id: str, **fields: Any) -> Dict[str, Any]:
        """Updates fields on a transaction and returns the mutation payload."""
        return await self._update_transaction({"id": id, **fields})

    async def _update_transaction(self, values: Dict[str, Any]) -> Dict[str, Any]:
        result = await self._execute(
            _UPDATE_TRANSACTION_MUTATION, variable_values={"input": values}
        )
        errors = (result.get("updateTransaction") or {}).get("errors")
        if errors:
            raise MonarchError(f"Failed to update transaction: {errors}")
        return result
