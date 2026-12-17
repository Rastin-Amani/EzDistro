export const router = $state({
	path: typeof window !== "undefined" ? window.location.pathname : "/",
	search: typeof window !== "undefined" ? window.location.search : "",
	url: typeof window !== "undefined"
		? window.location.pathname + window.location.search
		: "/",
});

let started = false;

export function navigate(target: string, opts: { replace?: boolean } = {}) {
	if (typeof window === "undefined") return;
	let url: URL;
	try {
		url = new URL(target, window.location.origin);
	} catch {
		window.location.href = target;
		return;
	}
	if (url.origin !== window.location.origin) {
		window.location.href = target;
		return;
	}
	const next = url.pathname + url.search + url.hash;
	const current = window.location.pathname + window.location.search + window.location.hash;
	if (next === current) {
		// Re-trigger page reload even if the URL did not change.
		window.dispatchEvent(new CustomEvent("ez:navigate-same"));
		return;
	}
	if (opts.replace) window.history.replaceState(null, "", next);
	else window.history.pushState(null, "", next);
	router.path = url.pathname;
	router.search = url.search;
	router.url = url.pathname + url.search;
	window.dispatchEvent(new CustomEvent("ez:navigate"));
}

export function replaceUrlSilently(target: string) {
	if (typeof window === "undefined") return;
	const url = new URL(target, window.location.origin);
	window.history.replaceState(null, "", url.pathname + url.search + url.hash);
	router.path = url.pathname;
	router.search = url.search;
	router.url = url.pathname + url.search;
}

export function isNativePath(path: string): boolean {
	return (
		path.startsWith("/auth/") ||
		path.startsWith("/api/") ||
		path.startsWith("/static/") ||
		path.startsWith("/help") ||
		path.startsWith("/docs") ||
		path.startsWith("/health") ||
		path.startsWith("/manifest.json") ||
		path.startsWith("/sw.js") ||
		path.startsWith("/favicon") ||
		path.startsWith("/offline") ||
		path.endsWith(".csv") ||
		path.endsWith(".txt") ||
		path.endsWith("/export") ||
		path.endsWith("/connect")
	);
}

export function initRouter() {
	if (started || typeof window === "undefined") return;
	started = true;
	window.addEventListener("popstate", () => {
		router.path = window.location.pathname;
		router.search = window.location.search;
		router.url = window.location.pathname + window.location.search;
		window.dispatchEvent(new CustomEvent("ez:navigate"));
	});
	document.addEventListener("click", (event) => {
		if (event.defaultPrevented || event.button !== 0) return;
		if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
		const anchor = (event.target as Element | null)?.closest?.("a");
		if (!anchor) return;
		const href = anchor.getAttribute("href");
		if (!href || href.startsWith("#") || href.startsWith("mailto:") || href.startsWith("tel:")) return;
		if (anchor.target && anchor.target !== "_self") return;
		if (anchor.hasAttribute("download")) return;
		if (anchor.dataset.native !== undefined) return;
		const url = new URL(href, window.location.href);
		if (url.origin !== window.location.origin) return;
		if (isNativePath(url.pathname)) return;
		event.preventDefault();
		navigate(url.pathname + url.search + url.hash);
	});
}
