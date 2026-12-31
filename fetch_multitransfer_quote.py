from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

API_URL = (
    "https://api.multitransfer.ru/anonymous/multi/"
    "multitransfer-fee-calc/v3/commissions"
)
OUTPUT_PATH = Path("output/quote-diagnostics.json")

PAYLOAD = {
    "countryCode": "AZE",
    "range": "ALL_PLUS_LIMITS",
    # Payment system ID observed in the successful Chrome request
    # for the selected "Все банки" card payout option.
    "paymentSystemId": "83f4f9a2-a2f2-48af-b532-1c2e0adde516",
    "money": {
        "acceptedMoney": {
            "amount": 1000,
            "currencyCode": "RUB",
        },
        "withdrawMoney": {
            "currencyCode": "AZN",
        },
    },
}

# These are ordinary public request headers observed in the successful
# browser request. No browser cookies, session IDs, CAPTCHA values,
# authorization tokens, or fabricated browser identity are sent.
HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Content-Type": "application/json",
    "Accept-Language": "ru",
    "Origin": "https://multitransfer.ru",
    "Referer": "https://multitransfer.ru/",
    "client-id": "multitransfer-web-id",
}


def decimal_or_none(value: object) -> str | None:
    if value is None:
        return None
    try:
        return format(Decimal(str(value)), "f")
    except (InvalidOperation, ValueError):
        return None


def find_all_banks_quote(data: dict) -> dict | None:
    fees = data.get("fees")
    if not isinstance(fees, list):
        return None

    for group in fees:
        if not isinstance(group, dict) or group.get("deliveryType") != "to_card":
            continue

        commissions = group.get("commissions")
        if not isinstance(commissions, list):
            continue

        for commission in commissions:
            if not isinstance(commission, dict):
                continue
            name = str(commission.get("nameCyrillic", "")).strip()
            if name != "Все банки":
                continue

            money = commission.get("money") or {}
            accepted = money.get("acceptedMoney") or {}
            received = money.get("withdrawMoney") or {}
            fee = money.get("acceptedTotalFee") or {}

            received_amount = decimal_or_none(received.get("amount"))
            if received.get("currencyCode") != "AZN" or received_amount is None:
                continue

            return {
                "deliveryType": group.get("deliveryType"),
                "commissionName": name,
                "acceptedAmountRub": decimal_or_none(accepted.get("amount")),
                "receivedAmountAzn": received_amount,
                "acceptedFeeRub": decimal_or_none(fee.get("amount")),
                "rateRubPerAzn": decimal_or_none(money.get("rate")),
                "paymentMethod": commission.get("paymentMethod"),
                "limit": commission.get("limit"),
            }

    return None


def write_report(report: dict) -> None:
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def main() -> int:
    report = {
        "capturedAtUtc": datetime.now(timezone.utc).isoformat(),
        "endpoint": API_URL,
        "requestedAmountRub": str(PAYLOAD["money"]["acceptedMoney"]["amount"]),
        "target": "to_card / Все банки",
        "paymentSystemId": PAYLOAD["paymentSystemId"],
        "requestPayload": PAYLOAD,
        "requestHeadersSent": sorted(HEADERS.keys()),
        "httpStatus": None,
        "apiError": None,
        "quote": None,
        "success": False,
    }

    request = Request(
        API_URL,
        data=json.dumps(PAYLOAD, separators=(",", ":")).encode("utf-8"),
        headers=HEADERS,
        method="POST",
    )

    try:
        # One request only: no retry loop, to avoid repeatedly querying the API.
        with urlopen(request, timeout=30) as response:
            status = response.status
            raw_body = response.read(2_000_000)
        report["httpStatus"] = status

    except HTTPError as exc:
        report["httpStatus"] = exc.code
        try:
            raw_body = exc.read(100_000)
        except Exception:
            raw_body = b""
        try:
            error_data = json.loads(raw_body.decode("utf-8", errors="replace"))
            report["apiError"] = error_data.get("error", error_data)
        except (json.JSONDecodeError, AttributeError):
            report["apiError"] = {
                "bodyPreview": raw_body.decode("utf-8", errors="replace")[:1000]
            }
        write_report(report)
        print(f"MultiTransfer API returned HTTP {exc.code}.")
        print(f"Diagnostic saved to {OUTPUT_PATH}.")
        return 2

    except (URLError, TimeoutError, OSError) as exc:
        report["apiError"] = {"type": type(exc).__name__, "message": str(exc)[:500]}
        write_report(report)
        print(f"Request failed: {type(exc).__name__}: {exc}")
        print(f"Diagnostic saved to {OUTPUT_PATH}.")
        return 2

    try:
        data = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        report["apiError"] = {"type": type(exc).__name__, "message": str(exc)[:500]}
        report["responsePreview"] = raw_body.decode("utf-8", errors="replace")[:1000]
        write_report(report)
        print("API response was not valid JSON.")
        return 2

    api_error = data.get("error") if isinstance(data, dict) else None
    report["apiError"] = api_error

    if isinstance(data, dict) and isinstance(api_error, dict):
        if api_error.get("code") not in (None, 0, "0"):
            write_report(report)
            print(
                "MultiTransfer API rejected the request: "
                f"code={api_error.get('code')}, "
                f"message={api_error.get('message')}"
            )
            print(f"Diagnostic saved to {OUTPUT_PATH}.")
            return 2

    quote = find_all_banks_quote(data) if isinstance(data, dict) else None
    report["quote"] = quote
    report["success"] = quote is not None
    write_report(report)

    if quote is None:
        print("API responded, but no 'Все банки' card quote was found.")
        print(f"Diagnostic saved to {OUTPUT_PATH}.")
        return 3

    print("Quote received successfully.")
    print(f"Transfer: {quote['acceptedAmountRub']} RUB")
    print(f"Recipient gets: {quote['receivedAmountAzn']} AZN")
    print(f"Rate: {quote['rateRubPerAzn']} RUB per AZN")
    print(f"Diagnostic saved to {OUTPUT_PATH}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
