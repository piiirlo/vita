/** The chart editor's auto-update: how long it waits after an edit before querying (so typing
 * or several quick changes make one query). The first load runs at once. A setting object, so
 * tests can set it to 0 and wait for results instead of racing the timer (Part 17). */
export const autoUpdate = { delayMs: 600 };
