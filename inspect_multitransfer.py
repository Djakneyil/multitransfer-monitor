from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeoutError

URL = "https://multitransfer.ru/transfer/azerbaijan?mtEntry=populyarnye_strany"
OUTPUT_DIR = Path("output")
AMOUNT_TO_SEND = "1000"

INSPECT_SCRIPT = r"""() => {
  const isVisible = (el) => {
    const r = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.display !== 'none' && s.visibility !== 'hidden';
  };
  const clean = (value, limit = 500) => (value || '').replace(/\s+/g, ' ').trim().slice(0, limit);
  const attrs = (el) => {
    const out = {};
    for (const name of ['id', 'name', 'type', 'placeholder', 'aria-label', 'role', 'inputmode', 'autocomplete', 'class', 'readonly', 'disabled']) {
      const value = el.getAttribute(name);
      if (value !== null) out[name] = value.slice(0, 300);
    }
    for (const name of el.getAttributeNames()) {
      if (name.startsWith('data-testid') || name.startsWith('data-name') || name.startsWith('data-cy')) {
        out[name] = (el.getAttribute(name) || '').slice(0, 200);
      }
    }
    return out;
  };
  const chain = (el) => {
    const result = [];
    let node = el;
    for (let level = 0; node && level < 5; level++, node = node.parentElement) {
      result.push({ level, tag: node.tagName.toLowerCase(), attrs: attrs(node), text: clean(node.innerText, 220) });
    }
    return result;
  };
  const fields = [...document.querySelectorAll('input, textarea, select, [role="combobox"], [role="spinbutton"]')]
    .filter(isVisible)
    .map((el, index) => {
      const labels = el.labels ? [...el.labels].map(x => clean(x.innerText, 120)) : [];
      let value = '';
      if (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement || el instanceof HTMLSelectElement) value = el.value || '';
      return { index, tag: el.tagName.toLowerCase(), attrs: attrs(el), labels, value: clean(value, 100), parentChain: chain(el) };
    });
  const controls = [...document.querySelectorAll('button, [role="button"], [role="radio"], [role="option"], label, input[type="radio"], input[type="checkbox"]')]
    .filter(isVisible)
    .map((el, index) => ({
      index,
      tag: el.tagName.toLowerCase(),
      attrs: attrs(el),
      text: clean(el.innerText || el.getAttribute('aria-label') || el.getAttribute('value'), 180),
      checked: el.getAttribute('aria-checked') ?? (('checked' in el) ? String(el.checked) : null),
      selected: el.getAttribute('aria-selected')
    }))
    .filter(x => x.text || x.attrs['aria-label'] || x.attrs['data-testid']);
  return {
    title: document.title,
    readyState: document.readyState,
    language: document.documentElement.lang || '',
    fields,
    controls,
    bodyText: clean(document.body ? document.body.innerText : '', 9000)
  };
}"""


def safe_url(url: str) -> str:
    parts = urlsplit(url)
    # Query parameters can contain session identifiers. Keep only the origin and path.
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


async def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    console_errors: list[str] = []
    failed_requests: list[str] = []
    http_errors: list[dict] = []
    response_tasks: set[asyncio.Task] = set()

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(
            locale="ru-RU",
            timezone_id="Asia/Baku",
            viewport={"width": 1440, "height": 1000},
            color_scheme="dark",
        )
        page = await context.new_page()

        page.on("console", lambda msg: console_errors.append(msg.text[:500]) if msg.type == "error" else None)
        page.on("pageerror", lambda exc: console_errors.append(str(exc)[:500]))
        page.on("requestfailed", lambda req: failed_requests.append(
            f"{req.method} {safe_url(req.url)}: {req.failure}"
        ))

        async def record_http_error(response):
            try:
                request = response.request
                headers = await request.all_headers()

                payload_summary = {}

                try:
                    payload = request.post_data_json

                    if isinstance(payload, dict):
                        money = payload.get("money", {})
                        accepted = money.get("acceptedMoney", {})
                        withdraw = money.get("withdrawMoney", {})

                        payload_summary = {
                            "countryCode": payload.get("countryCode"),
                            "range": payload.get("range"),
                            "amount": accepted.get("amount"),
                            "currencyFrom": accepted.get("currencyCode"),
                            "currencyTo": withdraw.get("currencyCode")
                        }
                except Exception:
                    pass

                item = {
                    "status": response.status,
                    "method": request.method,
                    "url": safe_url(response.url),
                    "resourceType": request.resource_type,
                    "requestHeaderPresence": {
                        "accept": bool(headers.get("accept")),
                        "content_type": bool(headers.get("content-type")),
                        "client_id": bool(headers.get("client-id")),
                        "fhprequestid": bool(headers.get("fhprequestid")),
                        "fhpsessionid": bool(headers.get("fhpsessionid")),
                        "origin_ok": headers.get("origin") == "https://multitransfer.ru",
                        "referer_ok": headers.get("referer", "").startswith(
                            "https://multitransfer.ru/"
                        ),
                        "headless_user_agent": "HeadlessChrome" in
                            headers.get("user-agent", "")
                    },
                    "requestPayloadSummary": payload_summary,
                    "responseRequestId": response.headers.get("x-request-id"),
                    "bodyPreview": ""
                }

                try:
                    item["bodyPreview"] = (await response.text())[:1000]
                except Exception:
                    pass

                http_errors.append(item)

            except Exception as exc:
                http_errors.append({
                    "captureError": str(exc)[:300]
                })

        def on_response(response):
            if response.status >= 400:
                task = asyncio.create_task(record_http_error(response))
                response_tasks.add(task)
                task.add_done_callback(response_tasks.discard)

        page.on("response", on_response)

        navigation_response = await page.goto(URL, wait_until="domcontentloaded", timeout=60000)
        await page.wait_for_timeout(5000)

        amount_locator = page.locator('input[name="amount"]')
        received_locator = page.locator('input[name="currencyAmount"]')
        amount_before = None
        amount_after = None
        received_value = None
        fill_error = None

        try:
            await amount_locator.wait_for(state="visible", timeout=15000)
            amount_before = await amount_locator.input_value()
            await amount_locator.fill(AMOUNT_TO_SEND, timeout=10000)
            # Blur the field so React/MUI form validation and recalculation handlers run.
            await amount_locator.press("Tab")
            amount_after = await amount_locator.input_value()
            # Wait for the calculated AZN input to become non-empty or for the result timeout.
            try:
                await page.wait_for_function(
                    """() => {
                      const el = document.querySelector('input[name="currencyAmount"]');
                      return !!el && (el.value || '').trim().length > 0;
                    }""",
                    timeout=25000,
                )
            except PlaywrightTimeoutError:
                pass
            await page.wait_for_timeout(2000)
            received_value = await received_locator.input_value() if await received_locator.count() else None
        except Exception as exc:
            fill_error = f"{type(exc).__name__}: {exc}"[:1000]

        # Allow asynchronous response-event handlers to finish.
        if response_tasks:
            await asyncio.gather(*list(response_tasks), return_exceptions=True)

        data = await page.evaluate(INSPECT_SCRIPT)
        data.update({
            "requestedUrl": safe_url(URL),
            "finalUrl": safe_url(page.url),
            "navigationHttpStatus": navigation_response.status if navigation_response else None,
            "capturedAtUtc": datetime.now(timezone.utc).isoformat(),
            "requestedAmountRub": AMOUNT_TO_SEND,
            "amountBeforeFill": amount_before,
            "amountAfterFill": amount_after,
            "calculatedAmountAzn": received_value,
            "fillError": fill_error,
            "quoteDetected": bool(received_value and received_value.strip()),
            "httpErrors": http_errors[:50],
            "consoleErrors": console_errors[:40],
            "failedRequests": failed_requests[:40],
        })

        (OUTPUT_DIR / "diagnostics.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        await page.screenshot(path=str(OUTPUT_DIR / "multitransfer.png"), full_page=True)
        await page.screenshot(path=str(OUTPUT_DIR / "multitransfer_viewport.png"), full_page=False)
        await browser.close()

    print(f"Navigation HTTP status: {data['navigationHttpStatus']}")
    print(f"Amount set to RUB: {data['amountAfterFill']!r}")
    print(f"Calculated AZN amount: {data['calculatedAmountAzn']!r}")
    print(f"Quote detected: {data['quoteDetected']}")
    print(f"HTTP error responses captured: {len(data['httpErrors'])}")
    for error in data["httpErrors"]:
        print(f"HTTP {error.get('status')} {error.get('method')} {error.get('url')}")
    if data["fillError"]:
        print(f"Amount input error: {data['fillError']}")
    print("Saved output/diagnostics.json and screenshots in output/.")


if __name__ == "__main__":
    asyncio.run(main())
