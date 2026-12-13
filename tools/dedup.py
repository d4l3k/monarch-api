"""
This finds duplicates in Monarch and prints (or hides) them.
"""
import argparse
import asyncio
import getpass
import os

import monarch


def build_client(args: argparse.Namespace) -> monarch.Client:
    token = args.token or os.environ.get("MONARCH_TOKEN")
    if token:
        return monarch.Client(token=token)

    username = args.username or input("Monarch email: ")
    password = args.password or getpass.getpass("Monarch password: ")
    try:
        return monarch.Client.login(
            username=username,
            password=password,
            totp=args.totp,
        )
    except monarch.MFARequiredError:
        code = input("MFA TOTP code: ").strip()
        return monarch.Client.login(
            username=username,
            password=password,
            totp=code,
        )
    except monarch.EmailOTPRequiredError:
        code = input("Email OTP code: ").strip()
        return monarch.Client.login(
            username=username,
            password=password,
            email_otp=code,
        )


async def run(m: monarch.Client, hide: bool) -> None:
    collisions = {}
    async for t in m.transactions_async():
        if t["hideFromReports"]:
            continue
        date = t["date"]
        amount = t["amount"]
        key = (date, amount)
        if key in collisions:
            ct = collisions[key]
            if (
                ct["plaidName"] == t["plaidName"]
                and ct["merchant"]["name"] != t["merchant"]["name"]
            ):
                if hide:
                    print(
                        f"hiding https://app.monarch.com/transactions/{t['id']} {t['merchant']['name']}"
                    )
                    await m.hide_transaction(t["id"])
                else:
                    print(f"possible collision - {date} {amount}:")
                    print(
                        f"1. https://app.monarch.com/transactions/{ct['id']} {ct['merchant']['name']}"
                    )
                    print(
                        f"2. https://app.monarch.com/transactions/{t['id']} {t['merchant']['name']}"
                    )
                    print(t)
                    print(ct)
                    print()
        else:
            collisions[key] = t


def main() -> None:
    parser = argparse.ArgumentParser(description="dedup transactions")
    parser.add_argument("--token", help="Monarch session token (or set MONARCH_TOKEN)")
    parser.add_argument("--username")
    parser.add_argument("--password")
    parser.add_argument("--totp")
    parser.add_argument(
        "--hide", action="store_true", help="hide duplicate transactions"
    )

    args = parser.parse_args()
    client = build_client(args)
    asyncio.run(run(client, hide=args.hide))


if __name__ == "__main__":
    main()
