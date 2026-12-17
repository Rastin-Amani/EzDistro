const STORAGE_KEY = "ezdistro-theme";
export type ThemeChoice = "system" | "light" | "dark";

function resolve(choice: ThemeChoice): "light" | "dark" {
	if (choice === "light" || choice === "dark") return choice;
	if (typeof window === "undefined") return "light";
	return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

export const theme = $state<{ choice: ThemeChoice; mode: "light" | "dark" }>({
	choice: "system",
	mode: "light",
});

let mediaQuery: MediaQueryList | null = null;

function syncDom(mode: "light" | "dark", choice: ThemeChoice) {
	if (typeof document === "undefined") return;
	const root = document.documentElement;
	root.classList.toggle("dark", mode === "dark");
	root.dataset.theme = mode === "dark" ? "ezdistro-dark" : "ezdistro";
	root.dataset.themeMode = mode;
	root.dataset.themeChoice = choice;
	const meta = document.querySelector('meta[name="theme-color"]');
	if (meta) meta.setAttribute("content", mode === "dark" ? "#1a1b21" : "#ffffff");
}

export function applyTheme(choice: ThemeChoice, persist = true) {
	const mode = resolve(choice);
	theme.choice = choice;
	theme.mode = mode;
	const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
	if (!reduce) {
		document.documentElement.classList.add("theme-switching");
		window.setTimeout(() => document.documentElement.classList.remove("theme-switching"), 260);
	}
	syncDom(mode, choice);
	if (persist) {
		try {
			localStorage.setItem(STORAGE_KEY, choice);
		} catch {
			/* private mode — cosmetic only */
		}
	}
}

export function setTheme(choice: ThemeChoice) {
	applyTheme(choice, true);
}

export function cycleTheme() {
	const order: ThemeChoice[] = ["light", "dark", "system"];
	const next = order[(order.indexOf(theme.choice) + 1) % order.length];
	setTheme(next);
}

export function initTheme() {
	let stored: string | null = null;
	try {
		stored = localStorage.getItem(STORAGE_KEY);
	} catch {
		stored = null;
	}
	const choice: ThemeChoice =
		stored === "light" || stored === "dark" || stored === "system" ? stored : "system";
	applyTheme(choice, false);
	if (typeof window !== "undefined") {
		mediaQuery = window.matchMedia("(prefers-color-scheme: dark)");
		const onChange = () => {
			if (theme.choice === "system") applyTheme("system", false);
		};
		if (mediaQuery.addEventListener) mediaQuery.addEventListener("change", onChange);
		else if ((mediaQuery as unknown as { addListener?: (cb: () => void) => void }).addListener)
			(mediaQuery as unknown as { addListener: (cb: () => void) => void }).addListener(onChange);
	}
}
