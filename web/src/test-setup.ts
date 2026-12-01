// jsdom has no matchMedia, which sonner's Toaster reads to follow the OS light/dark setting.
if (!window.matchMedia) {
  window.matchMedia = (query: string) =>
    ({
      // Tests run as if the user asked for reduced motion: counts and reveals show their final state at once.
      matches: query.includes("prefers-reduced-motion"),
      media: query,
      onchange: null,
      addEventListener: () => {},
      removeEventListener: () => {},
      addListener: () => {},
      removeListener: () => {},
      dispatchEvent: () => false,
    }) as MediaQueryList;
}

// Radix Checkbox measures itself with ResizeObserver, which jsdom also lacks.
if (typeof globalThis.ResizeObserver === "undefined") {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
}
