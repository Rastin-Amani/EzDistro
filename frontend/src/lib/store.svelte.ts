import { untrack } from "svelte";

export const uiState = $state({
	refreshVersion: 0,
	refreshName: "",
	loadingCount: 0,
});

type RefreshListener = (name: string) => void;
const listeners = new Set<RefreshListener>();

export function onRefresh(listener: RefreshListener): () => void {
	listeners.add(listener);
	return () => listeners.delete(listener);
}

export function emitRefresh(name: string) {
	untrack(() => {
		uiState.refreshName = name;
		uiState.refreshVersion += 1;
	});
	for (const listener of [...listeners]) {
		try {
			listener(name);
		} catch {
			/* listener errors must never break the event flow */
		}
	}
	window.dispatchEvent(new CustomEvent("ez:refresh", { detail: { name } }));
}

export function startLoading() {
	// Called synchronously from page-load $effects: untrack the read-modify-write
	// so the effect never subscribes to loadingCount and re-runs in a loop.
	untrack(() => {
		uiState.loadingCount += 1;
	});
}
export function stopLoading() {
	untrack(() => {
		uiState.loadingCount = Math.max(0, uiState.loadingCount - 1);
	});
}

const boot = (globalThis as any).__EZ_BOOT__ ?? {};

export const shellState = $state<{ context: Record<string, any> }>({
	context: {
		appName: boot.appName || "EzDistro",
		appVersion: boot.appVersion || "",
		user: boot.user || null,
	},
});

export function setShellContext(context: Record<string, any> | null | undefined) {
	if (!context) return;
	const next = untrack(() => ({ ...shellState.context }));
	if ("user" in context && context.user) next.user = context.user;
	if ("has_projects" in context) next.has_projects = context.has_projects;
	untrack(() => {
		shellState.context = next;
	});
}
