# monarch-api

An unofficial Monarch Python client. This project is not affiliated with Monarch
and done entirely as a side project.

The goal of this project is to make it easier to do external analysis and
billing for shared expenses. The initial focus is on listing transactions and
setting tags to track paid expenses.

## Install

```shell
pip install git+https://github.com/d4l3k/monarch-api.git
```

## Basic Usage

```py
import asyncio
import monarch

async def main():
    # Login with email/password (pass totp="123456" if MFA is enabled).
    # Uses trusted_device=True by default to obtain a long-lived session token.
    client = monarch.Client.login(
        username="you@example.com",
        password="...",
        totp="123456",
    )

    # Or reuse a saved token:
    # client = monarch.Client(token="...")

    # Or authenticate with browser cookies if login triggers a CAPTCHA:
    # client = monarch.Client.from_cookies("session_id=...; csrftoken=...")

    async for transaction in client.transactions_async():
        print(transaction)

    tags = await client.tags_async()
    accounts = await client.accounts_async()
    categories = await client.categories_async()

asyncio.run(main())
```

## License

This code is using GraphQL excerpts from the official Monarch web app as the
basis for the queries. There isn't any license on those but they may be
considered fair use as an API. Use at your own risk.

See [LICENSE](LICENSE).
