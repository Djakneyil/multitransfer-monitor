from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from playwright.async_api import async_playwright

URL = "https://multitransfer.ru/transfer/azerbaijan?mtEntry=populyarnye_strany"
OUTPUT_DIR = Path("output")

INSPECT_SCRIPT = r"""() => {
  const isVisible = (el) => {
    const r = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.display !== 'none' && s.visibility !== 'hidden';
  };
  const clean = (value, limit = 240) => (value || '').replace(/\s+/g, ' ').trim().slice(0, limit);
  const attrs = (el) => {
    const out = {};
    for (const name of ['id', 'name', 'type', 'placeholder', 'aria-label', 'role', 'inputmode', 'autocomplete', 'class']) {
      const value = el.getAttribute(name);
      if (value) out[name] = value.slice(0, 300);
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
      result.push({
        level,
        tag: node.tagName.toLowerCase(),
        attrs: attrs(node),
        text: clean(node.innerText, 220)
      });
    }
    return result;
  };
  const fields = [...document.querySelectorAll('input, textarea, select, [role="combobox"], [role="spinbutton"]')]
    .filter(isVisible)
    .map((el, index) => {
      const labels = el.labels ? [...el.labels].map(x => clean(x.innerText, 120)) : [];
      let value = '';
      if (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement || el instanceof HTMLSelectElement) {
        value = el.value || '';
      }
      return {
        index,
        tag: el.tagName.toLowerCase(),
        attrs: attrs(el),
        labels,
        value: clean(value, 100),
        parentChain: chain(el)
      };
    });
  const controls = [...document.querySelectorAll('button, [role="button"], [role="radio"], [role="option"], label')]
    .filter(isVisible)
    .map((el, index) => ({
      index,
      tag: el.tagName.toLowerCase(),
      attrs: attrs(el),
      text: clean(el.innerText || el.getAttribute('aria-label'), 180),
      checked: el.getAttribute('aria-checked'),
      selected: el.getAttribute('aria-selected')
    }))
    .filter(x => x.text || x.attrs['aria-label']);
  const bodyText = clean(document.body ? document.body.innerText : '', 7000);
  return {
    title: document.title,
    readyState: document.readyState,
    language: document.documentElement.lang || '',
    fields,
    controls,
    bodyText
  };
}"""


def safe_url(url: str) -> str:
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


async def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    console_errors: list[str] = []
    failed_requests: list[str] = []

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
        page.on("requestfailed", lambda req: failed_requests.append(f"{req.method} {safe_url(req.url)}: {req.failure}"))

        response = await page.goto(URL, wait_until="domcontentloaded", timeout=60000)
        await page.wait_for_timeout(9000)

        data = await page.evaluate(INSPECT_SCRIPT)
        data["requestedUrl"] = safe_url(URL)
        data["finalUrl"] = safe_url(page.url)
        data["httpStatus"] = response.status if response else None
        data["capturedAtUtc"] = datetime.now(timezone.utc).isoformat()
        data["consoleErrors"] = console_errors[:30]
        data["failedRequests"] = failed_requests[:30]

        (OUTPUT_DIR / "diagnostics.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        await page.screenshot(path=str(OUTPUT_DIR / "multitransfer.png"), full_page=True)
        await browser.close()

    print(f"HTTP status: {data['httpStatus']}")
    print(f"Page title: {data['title']}")
    print(f"Visible form fields: {len(data['fields'])}")
    for field in data["fields"]:
        print(
            f"FIELD #{field['index']}: tag={field['tag']} attrs={field['attrs']} "
            f"labels={field['labels']} value={field['value']!r}"
        )
        for parent in field["parentChain"][:3]:
            print(f"  PARENT[{parent['level']}]: {parent['tag']} {parent['attrs']} text={parent['text']!r}")
    print(f"Visible controls: {len(data['controls'])}")
    for control in data["controls"]:
        if control["text"]:
            print(f"CONTROL #{control['index']}: {control['text']!r} attrs={control['attrs']}")
    print("Saved output/diagnostics.json and output/multitransfer.png")


if __name__ == "__main__":
    asyncio.run(main())
