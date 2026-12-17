import "@testing-library/jest-dom/vitest";
import { cleanup, configure } from "@testing-library/react";
import { afterEach, vi } from "vitest";
import { autoUpdate } from "../charts/autoUpdate.ts";
import { resetColorMemory } from "../charts/palette.ts";
import { clearToasts } from "../components/toast.ts";

// findBy* / waitFor: a margin for CPU contention when the whole suite runs in parallel (other
// workers load the real Monaco). The chart editor used to need it because its 600 ms debounce
// ate into every wait; since Part 17 its first load runs at once and tests set the debounce
// to 0 (below), so waits end when the work does, not on a timer.
configure({ asyncUtilTimeout: 8000 });

// The chart editor queries right after an edit in tests (no 600 ms debounce): tests wait for
// results, not for a timer (Part 17). A query an edit must not make would still be scheduled
// before the test's next timer tick, so "no new query" checks stay meaningful.
autoUpdate.delayMs = 0;

afterEach(() => {
  // Chart colors follow values for the page session (charts/palette.ts): each test starts fresh.
  resetColorMemory();
  cleanup();
  localStorage.clear();
  clearToasts();
  vi.restoreAllMocks();
});

// jsdom doesn't implement these; TanStack Virtual and the grid use them.
class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??= ResizeObserverStub as unknown as typeof ResizeObserver;

// cmdk (command palette) scrolls the selected item into view; jsdom has no layout.
Element.prototype.scrollIntoView ??= function () {};

// Browser APIs the real Monaco touches when it loads (used by monacoSetup.test.ts).
document.queryCommandSupported ??= () => false;
window.matchMedia ??= (query: string) =>
  ({
    matches: false,
    media: query,
    onchange: null,
    addListener: () => undefined,
    removeListener: () => undefined,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
    dispatchEvent: () => false,
  }) as MediaQueryList;

// jsdom has no layout: every element is 0x0, so a virtualized grid would render no
// rows. Give elements a plausible size.
Object.defineProperties(HTMLElement.prototype, {
  offsetHeight: { configurable: true, get: () => 600 },
  offsetWidth: { configurable: true, get: () => 1000 },
  clientHeight: { configurable: true, get: () => 600 },
  clientWidth: { configurable: true, get: () => 1000 },
});
HTMLElement.prototype.getBoundingClientRect = function () {
  return { x: 0, y: 0, top: 0, left: 0, bottom: 600, right: 1000, width: 1000, height: 600, toJSON: () => ({}) };
};
