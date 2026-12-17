import { toast } from "svelte-sonner";
import { navigate, isNativePath } from "$lib/router.svelte";
import { emitRefresh, startLoading, stopLoading } from "$lib/store.svelte";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
export type Context = Record<string, any>;

export type UiEnvelope = {
	kind: string;
	status?: number;
	template?: string;
	context?: Context;
	location?: string;
	redirect?: string | null;
	events?: Record<string, unknown>;
	refresh?: boolean;
	message?: string;
	data?: unknown;
	html?: string;
};

async function parseEnvelope(response: Response): Promise<UiEnvelope> {
	const text = await response.text();
	try {
		const parsed = JSON.parse(text);
		if (parsed && typeof parsed === "object") return parsed as UiEnvelope;
	} catch {
		/* fall through */
	}
	if (!response.ok) {
		return { kind: "error", status: response.status, message: "Something went wrong; please try again." };
	}
	return { kind: "error", message: "Unexpected response from server." };
}

export async function uiGet(path: string, silent = false): Promise<UiEnvelope> {
	if (!silent) startLoading();
	try {
		const res = await fetch(`/api/ui/page?path=${encodeURIComponent(path)}`, {
			method: "GET",
			headers: { Accept: "application/json" },
			credentials: "same-origin",
		});
		if (!res.ok && res.status >= 500) {
			return { kind: "error", status: res.status, message: "Could not reach the server. Please try again." };
		}
		return await parseEnvelope(res);
	} catch {
		return { kind: "error", message: "Could not reach the server. Please try again." };
	} finally {
		if (!silent) stopLoading();
	}
}

function appendValue(fd: FormData, key: string, value: unknown) {
	if (value === undefined || value === null) return;
	if (value instanceof File || value instanceof Blob) {
		fd.append(key, value);
		return;
	}
	if (Array.isArray(value)) {
		for (const item of value) appendValue(fd, key, item);
		return;
	}
	if (typeof value === "boolean") {
		fd.append(key, value ? "1" : "");
		return;
	}
	fd.append(key, String(value));
}

export type ActionPayload = FormData | Record<string, unknown>;

export async function uiAction(
	target: string,
	payload: ActionPayload = {},
	method = "POST",
): Promise<UiEnvelope> {
	let fd: FormData;
	if (payload instanceof FormData) {
		fd = payload;
	} else {
		fd = new FormData();
		for (const [key, value] of Object.entries(payload)) appendValue(fd, key, value);
	}
	fd.set("_path", target);
	fd.set("_method", method);
	startLoading();
	try {
		const res = await fetch("/api/ui/action", {
			method: "POST",
			body: fd,
			headers: { "X-EZ-UI": "1", Accept: "application/json" },
			credentials: "same-origin",
		});
		if (!res.ok && res.status >= 500) {
			return { kind: "error", status: res.status, message: "Could not reach the server. Please try again." };
		}
		return await parseEnvelope(res);
	} catch {
		return { kind: "error", message: "Could not reach the server. Please try again." };
	} finally {
		stopLoading();
	}
}

export function collectForm(form: HTMLFormElement, submitter?: HTMLElement | null): FormData {
	const fd = new FormData();
	for (const element of Array.from(form.elements)) {
		const el = element as HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement;
		const name = el.name;
		if (!name || el.disabled) continue;
		if (el instanceof HTMLInputElement) {
			if ((el.type === "checkbox" || el.type === "radio") && !el.checked) continue;
			if (el.type === "file") {
				if (el.files && el.files.length) {
					for (const file of Array.from(el.files)) fd.append(name, file);
				}
				continue;
			}
			fd.append(name, el.value);
		} else if (el instanceof HTMLSelectElement) {
			if (el.multiple) {
				for (const opt of Array.from(el.selectedOptions)) fd.append(name, opt.value);
			} else fd.append(name, el.value);
		} else if (el instanceof HTMLTextAreaElement) {
			fd.append(name, el.value);
		}
	}
	if (submitter && (submitter instanceof HTMLButtonElement || submitter instanceof HTMLInputElement)) {
		if (submitter.name) fd.append(submitter.name, submitter.value);
	}
	return fd;
}

function scheduleRedirect(url: string, delay = 1200) {
	window.setTimeout(() => {
		if (isNativePath(new URL(url, window.location.origin).pathname)) window.location.href = url;
		else navigate(url);
	}, delay);
}

function showToast(message: string, type = "info") {
	if (!message) return;
	switch (type) {
		case "success":
			toast.success(message);
			break;
		case "error":
			toast.error(message);
			break;
		case "warning":
			toast.warning(message);
			break;
		default:
			toast.info(message);
	}
}

function isSameLocation(target: string): boolean {
	try {
		const url = new URL(target, window.location.origin);
		return url.pathname + url.search === window.location.pathname + window.location.search;
	} catch {
		return false;
	}
}

export function handleEnvelope(env: UiEnvelope): UiEnvelope {
	if (!env || typeof env !== "object") return env;
	if (env.kind === "error") {
		if (env.message) toast.error(env.message);
		return env;
	}
	if (env.kind === "redirect" && env.location) {
		const url = env.location;
		const same = isSameLocation(url);
		if (isNativePath(new URL(url, window.location.origin).pathname)) window.location.href = url;
		else navigate(url, { replace: true });
		if (same) emitRefresh("navigate");
		return env;
	}
	if (env.kind === "events") {
		const events = env.events || {};
		for (const [name, raw] of Object.entries(events)) {
			const data = (raw ?? {}) as Record<string, unknown>;
			if (name === "show-toast") {
				if (typeof raw === "string") showToast(raw);
				else showToast(String(data.message ?? ""), String(data.type ?? "info"));
			} else if (name === "analytics-event") {
				/* analytics best-effort — ignored */
			} else if (name === "delayed-redirect") {
				const url = typeof raw === "string" ? raw : String(data.url ?? "");
				if (url) scheduleRedirect(url);
			} else if (name === "redirect" && data.url) {
				navigate(String(data.url));
			} else if (name.toLowerCase().includes("refresh") || name === "content-changed") {
				emitRefresh(name);
			}
		}
		if (env.redirect) {
			const target = env.redirect;
			const same = isSameLocation(target);
			if (isNativePath(new URL(target, window.location.origin).pathname)) window.location.href = target;
			else navigate(target);
			if (same) emitRefresh("navigate");
		}
		if (env.location) {
			const same = isSameLocation(env.location);
			if (isNativePath(new URL(env.location, window.location.origin).pathname))
				window.location.href = env.location;
			else navigate(env.location);
			if (same) emitRefresh("navigate");
		}
		if (env.refresh) emitRefresh("refresh");
	}
	return env;
}

export async function getPage(path: string): Promise<UiEnvelope> {
	return handleEnvelope(await uiGet(path));
}

export async function runAction(
	target: string,
	payload: ActionPayload = {},
	method = "POST",
): Promise<UiEnvelope> {
	return handleEnvelope(await uiAction(target, payload, method));
}

export async function submitForm(
	form: HTMLFormElement,
	submitter: HTMLElement | null,
	target?: string,
): Promise<UiEnvelope> {
	const action = target || form.getAttribute("data-action") || form.getAttribute("action") || "";
	const method = (form.getAttribute("data-method") || "POST").toUpperCase();
	return runAction(action, collectForm(form, submitter), method);
}

export async function getPartial(path: string, silent = false): Promise<UiEnvelope> {
	return uiGet(path, silent);
}

export function isErrorEnvelope(env: UiEnvelope): boolean {
	if (!env) return true;
	if (env.kind === "error" || env.kind === "not_found") return true;
	if (env.kind === "events") {
		const toast = (env.events?.["show-toast"] ?? null) as Record<string, unknown> | string | null;
		if (typeof toast === "string") return false;
		const type = String(toast?.type ?? "info");
		return type === "error";
	}
	return false;
}

export function eventMessage(env: UiEnvelope): string {
	const toast = (env.events?.["show-toast"] ?? null) as Record<string, unknown> | string | null;
	if (typeof toast === "string") return toast;
	return String(toast?.message ?? "");
}

/** Run a mutation and quietly refresh the current page when it succeeds. */
export async function act(
	target: string,
	payload: ActionPayload = {},
	method = "POST",
): Promise<UiEnvelope> {
	const env = await runAction(target, payload, method);
	if (!isErrorEnvelope(env)) emitRefresh("refresh");
	return env;
}
