"""The real renderer: headless Chromium through Playwright (Part 19 round 2).

Playwright and its Chromium are installed only in the scheduler image (backend/Dockerfile,
target `scheduler`), never in the web backend's. Without them every render reports why and
the email goes out with values and the link only.

The page is the app's own `/render/<token>` (settings.vita_render_url: the frontend inside the
Docker network), in the light theme with reduced motion (no chart animations), at 2x for sharp
text. Its `/internal/render/...` calls are sent by Playwright straight to the backend
(settings.vita_internal_api_url) with the `X-Vita-Render` key; the page itself never sees it.
Each chart box says when it's done (`data-render-state` ready / error); a chart that doesn't
finish within the per-chart timeout is left out, the others are still taken.
"""

import logging
from typing import Any

from app.config import settings
from app.schedules.render import HEADER, PDF_WIDTH, RenderJob, RenderResult, internal_key

log = logging.getLogger(__name__)

OPEN_TIMEOUT_MS = 90_000  # the first open in dev also compiles the page (Vite)


class PlaywrightRenderer:
    def render(self, job: RenderJob) -> RenderResult:
        try:
            from playwright.sync_api import Error as BrowserError
            from playwright.sync_api import TimeoutError as BrowserTimeout
            from playwright.sync_api import sync_playwright
        except ImportError:
            return RenderResult(
                error="chart images are drawn by the scheduler service, and its browser "
                "isn't available here"
            )
        result = RenderResult()
        per_chart_ms = settings.vita_render_chart_timeout_seconds * 1000
        base = settings.vita_render_url.rstrip("/")
        api = settings.vita_internal_api_url.rstrip("/")

        def forward(route: Any, request: Any) -> None:
            rest = request.url.split("/internal/render", 1)[1]
            headers = {**request.headers, HEADER: internal_key()}
            response = route.fetch(url=f"{api}/internal/render{rest}", headers=headers)
            route.fulfill(response=response)

        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch()
                try:
                    width = job.width if job.mode == "images" else PDF_WIDTH
                    context = browser.new_context(
                        viewport={"width": width + 48, "height": 900},
                        device_scale_factor=2 if job.mode == "images" else 1,
                        color_scheme="light",
                        reduced_motion="reduce",
                        locale="en-US",
                    )
                    page = context.new_page()
                    page.route("**/internal/render/**", forward)
                    page.goto(f"{base}/render/{job.token}", timeout=OPEN_TIMEOUT_MS)
                    page.wait_for_selector("[data-render-open]", timeout=OPEN_TIMEOUT_MS)
                    failed = page.get_attribute("[data-render-open]", "data-render-open")
                    if failed and failed != "ok":
                        result.error = failed
                    elif job.mode == "pdf":
                        total = per_chart_ms * max(1, len(job.chart_ids))
                        page.wait_for_selector("[data-render-done]", timeout=total)
                        result.pdf = page.pdf(
                            width=f"{PDF_WIDTH}px",
                            height=f"{page.evaluate('document.body.scrollHeight') + 40}px",
                            print_background=True,
                        )
                    else:
                        for chart_id in job.chart_ids:
                            box = f'[data-chart-id="{chart_id}"]'
                            try:
                                page.wait_for_selector(
                                    f"{box}[data-render-state]", timeout=per_chart_ms
                                )
                            except BrowserTimeout:
                                seconds = settings.vita_render_chart_timeout_seconds
                                result.failed[chart_id] = f"took longer than {seconds} seconds"
                                continue
                            if page.get_attribute(box, "data-render-state") != "ready":
                                reason = page.get_attribute(box, "data-render-error")
                                result.failed[chart_id] = reason or "couldn't be drawn"
                                continue
                            result.images[chart_id] = page.locator(box).screenshot(
                                type="png", animations="disabled"
                            )
                finally:
                    browser.close()
        except BrowserTimeout:
            result.error = "the chart page didn't open in time"
        except BrowserError as exc:
            log.warning("Render failed", exc_info=True)
            result.error = f"the browser failed ({str(exc).splitlines()[0][:200]})"
        return result
