export type StatusTone = "neutral" | "info" | "success" | "warning" | "error";

const STATUS_LABELS: Record<string, string> = {
	pending: "Pending",
	retrying: "Awaiting retry",
	running: "Running",
	completed: "Completed",
	failed: "Failed",
	cancelled: "Cancelled",
	planned: "Planned",
	queued: "Queued",
	planning: "Outlining",
	outline_ready: "Outline ready",
	writing: "Writing",
	review: "Review",
	approved: "Approved",
	sent_back: "Returned",
	publishing: "Publishing",
	published: "Published",
	skipped: "Rejected",
	skipped_duplicate: "Duplicate",
	draft: "Draft",
	generating: "Generating",
	optimizing: "Optimizing",
	ready: "Ready",
	uploading: "Uploading",
	done: "Done",
	indexed: "Indexed",
	deleted: "Deleted",
	suggested: "Suggested",
	preparing: "Preparing",
	scheduled: "Scheduled",
	dismissed: "Dismissed",
	uncertain: "Uncertain",
	idle: "Idle",
	active: "Active",
	paused: "Paused",
	archived: "Archived",
	automatic: "Automatic",
	review_first: "Review first",
	strong: "Strong",
	possible: "Possible",
	needs_research: "Needs research",
	waiting_for_source: "Waiting for source",
	needs_evidence: "Needs evidence",
	needs_account: "Needs account",
	manual: "Manual",
	schedule: "Schedule",
	healthy: "Healthy",
	degraded: "Degraded",
	unhealthy: "Unhealthy",
	unknown: "Unknown",
	info: "Info",
	warning: "Warning",
	error: "Error",
	debug: "Debug",
	"job.created": "Job created",
	"job.claimed": "Job claimed",
	"job.started": "Job started",
	"job.stage_started": "Stage started",
	"job.stage_completed": "Stage completed",
	"job.retry_scheduled": "Retry scheduled",
	"job.provider_error": "Provider error",
	"job.completed": "Job completed",
	"job.failed": "Job failed",
	"job.cancelled": "Job cancelled",
	provider_call: "Provider call",
	awaiting_payment: "Awaiting payment",
	partially_paid: "Partially paid",
	paid: "Paid",
	refunded: "Refunded",
	expired: "Expired",
	needs_review: "Needs review",
	open: "Open",
	high: "High",
	medium: "Medium",
	low: "Low",
	applied: "Applied",
	verified: "Verified",
	unverified: "Unverified",
	unverifiable: "Unverifiable",
	missing: "Missing",
	rolled_back: "Rolled back",
};

const STATUS_TONES: Record<string, StatusTone> = {
	pending: "info",
	retrying: "warning",
	running: "warning",
	completed: "success",
	failed: "error",
	cancelled: "neutral",
	planned: "neutral",
	queued: "info",
	planning: "warning",
	outline_ready: "info",
	writing: "warning",
	review: "warning",
	approved: "success",
	sent_back: "warning",
	publishing: "warning",
	published: "success",
	skipped: "neutral",
	skipped_duplicate: "neutral",
	draft: "neutral",
	generating: "warning",
	optimizing: "warning",
	ready: "success",
	uploading: "warning",
	done: "success",
	indexed: "success",
	deleted: "neutral",
	suggested: "neutral",
	preparing: "info",
	scheduled: "info",
	dismissed: "neutral",
	uncertain: "warning",
	idle: "neutral",
	active: "success",
	paused: "warning",
	archived: "neutral",
	automatic: "success",
	review_first: "info",
	strong: "success",
	possible: "info",
	needs_research: "warning",
	waiting_for_source: "warning",
	needs_evidence: "warning",
	needs_account: "warning",
	manual: "info",
	schedule: "warning",
	healthy: "success",
	degraded: "warning",
	unhealthy: "error",
	unknown: "neutral",
	info: "info",
	warning: "warning",
	error: "error",
	debug: "neutral",
	awaiting_payment: "info",
	partially_paid: "warning",
	paid: "success",
	refunded: "neutral",
	expired: "neutral",
	needs_review: "warning",
	open: "info",
	high: "error",
	medium: "warning",
	low: "neutral",
	applied: "info",
	verified: "success",
	unverified: "warning",
	unverifiable: "neutral",
	missing: "warning",
	rolled_back: "neutral",
};

export function statusLabel(status: string | null | undefined): string {
	if (!status) return "—";
	return STATUS_LABELS[status] ?? status.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase());
}

export function statusTone(status: string | null | undefined): StatusTone {
	if (!status) return "neutral";
	if (status.startsWith("job.")) {
		if (status.includes("fail") || status.includes("error")) return "error";
		if (status.includes("completed")) return "success";
		if (status.includes("retry")) return "warning";
		if (status.includes("cancel")) return "neutral";
		return "info";
	}
	if (status.startsWith("provider")) return "info";
	return STATUS_TONES[status] ?? "neutral";
}

function parseUtc(value: string | null | undefined): Date | null {
	if (!value) return null;
	const clean = String(value).replace("Z", "").split("+")[0].trim();
	const m = clean.match(/^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2}))?/);
	if (m) {
		return new Date(Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], +(m[6] ?? 0)));
	}
	const d = new Date(clean);
	return Number.isNaN(d.getTime()) ? null : d;
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function locDate(value: string | null | undefined): string {
	if (!value) return "";
	const d = parseUtc(value);
	if (!d) return String(value);
	return `${MONTHS[d.getUTCMonth()]} ${d.getUTCDate()}, ${d.getUTCFullYear()}`;
}

export function locDt(value: string | null | undefined): string {
	if (!value) return "";
	const d = parseUtc(value);
	if (!d) return String(value);
	const hh = String(d.getUTCHours()).padStart(2, "0");
	const mm = String(d.getUTCMinutes()).padStart(2, "0");
	return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}-${String(d.getUTCDate()).padStart(2, "0")}, ${hh}:${mm}`;
}

export function relTime(value: string | null | undefined): string {
	if (!value) return "";
	const d = parseUtc(value);
	if (!d) return String(value);
	const diff = Math.max(0, Date.now() - d.getTime()) / 1000;
	if (diff < 60) return "just now";
	if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
	if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
	if (diff < 604800) return `${Math.floor(diff / 86400)}d ago`;
	return locDate(value);
}

export function locInt(value: unknown): string {
	if (value === null || value === undefined || value === "") return "—";
	const n = Number(value);
	if (Number.isNaN(n)) return String(value);
	return n.toLocaleString("en-US");
}

export function locNum(value: unknown, digits = 2): string {
	if (value === null || value === undefined || value === "") return "—";
	const n = Number(value);
	if (Number.isNaN(n)) return String(value);
	return n.toLocaleString("en-US", { maximumFractionDigits: digits });
}

export function moneyCents(value: unknown): string {
	if (value === null || value === undefined || value === "") return "—";
	const n = Number(value);
	if (Number.isNaN(n)) return String(value);
	const cents = Math.round(n);
	const sign = cents < 0 ? "-" : "";
	return `${sign}$${Math.floor(Math.abs(cents) / 100)}.${String(Math.abs(cents) % 100).padStart(2, "0")}`;
}

export function moneyUsd(value: unknown): string {
	if (value === null || value === undefined || value === "") return "—";
	const n = Number(value);
	if (Number.isNaN(n)) return String(value);
	return `$${n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export function percent(part: number, total: number): number {
	if (!total) return 0;
	return Math.round((part / total) * 100);
}

export function initial(name: string | null | undefined): string {
	return (name ?? "?").trim().slice(0, 1).toUpperCase() || "?";
}

export function firstWord(value: unknown, fallback = ""): string {
	if (typeof value !== "string") return fallback;
	return value.split(/\s+/)[0] || fallback;
}

export function truncate(value: string, max: number): string {
	if (value.length <= max) return value;
	return value.slice(0, max - 1) + "…";
}

export type Option = { value: string; label: string };

export function toOptions(list: unknown): Option[] {
	if (!Array.isArray(list)) return [];
	return list.map((item) => {
		if (Array.isArray(item)) {
			const [value, label] = item;
			return { value: String(value ?? ""), label: String(label ?? value ?? "") };
		}
		if (item && typeof item === "object") {
			const obj = item as Record<string, unknown>;
			const value = String(obj.value ?? obj.id ?? "");
			const label = String(obj.label ?? obj.name ?? value);
			return { value, label };
		}
		return { value: String(item ?? ""), label: String(item ?? "") };
	});
}

export function toInt(value: unknown, fallback = 0): number {
	const n = Number(value);
	return Number.isFinite(n) ? Math.trunc(n) : fallback;
}

export function listOf<T = any>(value: unknown): T[] {
	return Array.isArray(value) ? (value as T[]) : [];
}
