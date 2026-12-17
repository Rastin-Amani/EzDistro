<script lang="ts">
	import { onDestroy } from "svelte";
	import {
		ChevronDown,
		Cpu,
		TriangleAlert,
		Copy,
		Check,
	} from "@lucide/svelte";
	import { Button } from "$lib/components/ui/button";
	import { Badge } from "$lib/components/ui/badge";
	import PageHeader from "$lib/components/app/PageHeader.svelte";
	import { getPage } from "$lib/api";
	import { router } from "$lib/router.svelte";
	import { onRefresh, setShellContext, startLoading, stopLoading } from "$lib/store.svelte";
	import { listOf, toInt, locDt, relTime } from "$lib/format";

	let ctx = $state<Record<string, any> | null>(null);
	let loadError = $state("");
	let seq = 0;
	let copiedCmd = $state("");

	async function load(showSpinner = true) {
		const mySeq = ++seq;
		if (showSpinner) startLoading();
		try {
			const env = await getPage("/workers");
			if (mySeq !== seq) return;
			if (env.kind === "template") {
				ctx = env.context ?? {};
				setShellContext(ctx);
				loadError = "";
			} else if (env.kind === "error") {
				loadError = env.message || "Could not load workers.";
			}
		} finally {
			if (showSpinner) stopLoading();
		}
	}

	$effect(() => {
		void router.url;
		void load();
	});
	const off = onRefresh(() => void load(false));
	onDestroy(off);

	const timer = setInterval(() => void load(false), 5000);
	onDestroy(() => clearInterval(timer));

	let workers = $derived(listOf<Record<string, any>>(ctx?.workers));
	let online = $derived(workers.filter((w) => w.status !== "offline"));
	let offline = $derived(workers.filter((w) => w.status === "offline"));
	let queue = $derived<Record<string, number>>(ctx?.queue ?? {});
	let activeCount = $derived(toInt(ctx?.active_count));
	let schedulerHeartbeat = $derived<Record<string, any> | null>(ctx?.scheduler_heartbeat ?? null);
	let recentFailed = $derived(listOf<Record<string, any>>(ctx?.recent_failed));
	let appVersion = $derived(String(ctx?.app_version || ""));
	let restartCommands = $derived(listOf<Record<string, any>>(ctx?.restart_commands));

	const rail = [
		{ key: "active", label: "Worker online", dot: "bg-success", note: "Heartbeat within the last 45 seconds" },
		{ key: "running", label: "Running jobs", dot: "bg-warning", note: "All workers" },
		{ key: "pending", label: "Queued", dot: "bg-primary", note: "Waiting to claim" },
		{ key: "retrying", label: "Retry", dot: "bg-warning", note: "With exponential backoff" },
		{ key: "failed", label: "Failed", dot: "bg-destructive", note: "Needs attention" },
	];

	function railValue(key: string): number {
		if (key === "active") return activeCount;
		return toInt(queue[key]);
	}

	async function copyCommand(command: string) {
		try {
			await navigator.clipboard.writeText(command);
			copiedCmd = command;
			window.setTimeout(() => {
				if (copiedCmd === command) copiedCmd = "";
			}, 1600);
		} catch {
			/* clipboard unavailable */
		}
	}

	function workerDot(status: string) {
		if (status === "active") return "bg-success";
		if (status === "stale") return "bg-warning";
		return "bg-muted-foreground/40";
	}
</script>

<PageHeader title="Workers" subtitle="Live status of worker processes, the job queue and automatic schedule health." eyebrow="Operations & monitoring">
	<Badge variant="secondary" class="gap-1.5 bg-success/10 text-success">
		<span class="size-1.5 rounded-full bg-success motion-safe:animate-pulse" aria-hidden="true"></span>
		Live · refreshes every 5 seconds
	</Badge>
</PageHeader>

{#if loadError && !ctx}
	<div class="rounded-xl border border-destructive/25 bg-destructive/5 p-5 text-sm">
		<p class="font-semibold">{loadError}</p>
		<Button variant="outline" size="sm" class="mt-3" onclick={() => void load()}>Try again</Button>
	</div>
{:else if !ctx}
	<div class="animate-pulse-soft space-y-5" aria-busy="true">
		<div class="h-32 rounded-xl border border-border bg-card"></div>
		<div class="h-48 rounded-xl border border-border bg-card"></div>
		<div class="grid gap-5 lg:grid-cols-2">
			<div class="h-48 rounded-xl border border-border bg-card"></div>
			<div class="h-48 rounded-xl border border-border bg-card"></div>
		</div>
	</div>
{:else}
	<div id="workers-content" class="flex flex-col gap-5">
		<section class="surface overflow-hidden" aria-labelledby="workers-status-title">
			<div class="flex flex-wrap items-center justify-between gap-2 border-b border-border px-5 py-3.5">
				<h2 id="workers-status-title" class="mono-label text-muted-foreground">Live status</h2>
				<span class="text-xs text-muted-foreground">All workers</span>
			</div>
			<dl class="grid grid-cols-2 gap-px bg-border sm:grid-cols-5">
				{#each rail as item (item.key)}
					{@const value = railValue(item.key)}
					<div class="flex min-w-0 flex-col gap-2 bg-card px-5 py-4">
						<dt class="flex items-center gap-2">
							<span class="size-1.5 flex-none rounded-full {item.dot}" aria-hidden="true"></span>
							<span class="truncate mono-label text-muted-foreground">{item.label}</span>
						</dt>
						<dd class="text-[1.75rem] font-extrabold leading-none tracking-[-0.04em] tabular-nums {item.key === 'failed' && value ? 'text-destructive' : ''}">
							{value}
						</dd>
						<p class="truncate text-xs text-muted-foreground" title={item.note}>{item.note}</p>
					</div>
				{/each}
			</dl>
		</section>

		<section class="surface overflow-hidden" aria-labelledby="workers-processes-title">
			<div class="flex flex-wrap items-center justify-between gap-2 border-b border-border px-5 py-3.5">
				<h2 id="workers-processes-title" class="mono-label text-muted-foreground">Worker processes</h2>
				<span class="text-xs tabular-nums text-muted-foreground">
					{online.length} online{#if offline.length} · {offline.length} offline{/if}
				</span>
			</div>

			{#if workers.length}
				<ul class="divide-y divide-border">
					{#each online as w (w.workerId ?? `${w.hostname}-${w.pid}`)}
						{@render workerRow(w)}
					{:else}
						<li class="px-5 py-4 text-sm text-muted-foreground">No worker is currently online.</li>
					{/each}
				</ul>

				{#if offline.length}
					<details id="workers-offline" class="group border-t border-border">
						<summary class="flex cursor-pointer select-none items-center gap-2 px-5 py-3 text-xs text-muted-foreground transition-colors hover:bg-muted/60">
							<span class="font-medium">Offline workers</span>
							<Badge variant="secondary" class="bg-secondary text-secondary-foreground tabular-nums">{offline.length}</Badge>
							<span class="text-muted-foreground">show / hide</span>
							<ChevronDown class="ms-auto size-3.5 transition-transform group-open:rotate-180" aria-hidden="true" />
						</summary>
						<ul class="divide-y divide-border border-t border-border">
							{#each offline as w (w.workerId ?? `${w.hostname}-${w.pid}`)}
								{@render workerRow(w)}
							{/each}
						</ul>
					</details>
				{/if}
			{:else}
				<div class="flex flex-col items-center justify-center gap-2.5 px-5 py-14 text-center">
					<span class="grid size-12 place-items-center rounded-xl bg-muted text-muted-foreground" aria-hidden="true">
						<Cpu class="size-6" strokeWidth={1.6} />
					</span>
					<p class="text-[0.9375rem] font-semibold text-foreground/80">No workers are running</p>
					<p class="max-w-sm text-sm leading-relaxed text-muted-foreground">Run the worker process so jobs and schedules are processed.</p>
					<code class="mt-2 inline-block rounded-[10px] bg-muted px-3 py-1.5 font-mono text-sm" dir="ltr">make worker</code>
				</div>
			{/if}
		</section>

		<div class="grid grid-cols-1 items-start gap-5 lg:grid-cols-2">
			<section class="surface overflow-hidden" aria-labelledby="scheduler-title">
				<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
					<h2 id="scheduler-title" class="mono-label text-muted-foreground">Automatic schedules</h2>
					<span class="text-xs text-muted-foreground">Every 60 seconds</span>
				</div>
				<div class="p-5">
					{#if schedulerHeartbeat}
						<dl class="flex flex-col gap-2.5 text-sm">
							<div class="flex items-baseline justify-between gap-3">
								<dt class="text-muted-foreground">Last check</dt>
								<dd class="tabular-nums text-foreground/80">{locDt(schedulerHeartbeat.lastPollAt)}</dd>
							</div>
							<div class="flex items-baseline justify-between gap-3">
								<dt class="text-muted-foreground">Schedules due</dt>
								<dd class="font-semibold tabular-nums">{toInt(schedulerHeartbeat.due)}</dd>
							</div>
							<div class="flex items-baseline justify-between gap-3">
								<dt class="text-muted-foreground">Jobs created</dt>
								<dd class="font-semibold tabular-nums {toInt(schedulerHeartbeat.created) > 0 ? 'text-success' : ''}">{toInt(schedulerHeartbeat.created)}</dd>
							</div>
						</dl>
						{#if schedulerHeartbeat.failed}
							<p class="mt-3 flex items-start gap-2 rounded-[10px] bg-destructive/5 px-3 py-2 text-xs leading-relaxed text-destructive">
								<TriangleAlert class="mt-0.5 size-3.5 flex-none" aria-hidden="true" />
								Errors occurred in {toInt(schedulerHeartbeat.failed)} schedule(s) — check the worker log.
							</p>
						{/if}
					{:else}
						<p class="text-sm text-muted-foreground">The worker has not checked schedules yet.</p>
					{/if}
					<p class="mt-3 border-t border-border pt-3 text-xs leading-relaxed text-muted-foreground">
						Every 60 seconds the worker checks due schedules and creates jobs.
					</p>
				</div>
			</section>

			<section class="surface overflow-hidden" aria-labelledby="queue-title">
				<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
					<h2 id="queue-title" class="mono-label text-muted-foreground">Job queue</h2>
					<Button variant="ghost" size="xs" href="/jobs">All jobs</Button>
				</div>
				<div class="flex flex-col gap-1.5 p-5 text-sm">
					<a href="/jobs?status=pending" class="flex items-center gap-3 rounded-[10px] border border-border px-3 py-2.5 transition-colors hover:bg-muted/60">
						<span class="size-1.5 flex-none rounded-full bg-primary" aria-hidden="true"></span>
						<span class="min-w-0 flex-1 truncate">Queued (waiting to claim)</span>
						<b class="tabular-nums">{toInt(queue.pending)}</b>
					</a>
					<a href="/jobs?status=retrying" class="flex items-center gap-3 rounded-[10px] border border-border px-3 py-2.5 transition-colors hover:bg-muted/60">
						<span class="size-1.5 flex-none rounded-full bg-warning" aria-hidden="true"></span>
						<span class="min-w-0 flex-1 truncate">Retry</span>
						<b class="tabular-nums">{toInt(queue.retrying)}</b>
					</a>
					<a href="/jobs?status=running" class="flex items-center gap-3 rounded-[10px] border border-border px-3 py-2.5 transition-colors hover:bg-muted/60">
						<span class="size-1.5 flex-none rounded-full bg-warning" aria-hidden="true"></span>
						<span class="min-w-0 flex-1 truncate">Running</span>
						<b class="tabular-nums">{toInt(queue.running)}</b>
					</a>
					<a href="/jobs?status=failed" class="flex items-center gap-3 rounded-[10px] border border-destructive/20 bg-destructive/5 px-3 py-2.5 transition-colors hover:bg-destructive/10">
						<span class="size-1.5 flex-none rounded-full bg-destructive" aria-hidden="true"></span>
						<span class="min-w-0 flex-1 truncate font-medium text-destructive">Failed</span>
						<b class="tabular-nums text-destructive">{toInt(queue.failed)}</b>
					</a>
				</div>
			</section>
		</div>

		<details class="surface group overflow-hidden">
			<summary class="flex cursor-pointer select-none items-center gap-2 px-5 py-3.5 transition-colors hover:bg-muted/60">
				<h2 class="mono-label text-muted-foreground">Restart the worker</h2>
				<span class="hidden text-xs text-muted-foreground sm:inline">Only needed after a code change</span>
				<ChevronDown class="ms-auto size-4 flex-none text-muted-foreground transition-transform group-open:rotate-180" aria-hidden="true" />
			</summary>
			<div class="flex flex-col gap-3 border-t border-border p-5">
				<p class="text-xs leading-relaxed text-muted-foreground">
					After every code change the worker must be restarted to run the new version.
					If a worker's version differs from the web version (v{appVersion}), it gets a “Needs restart” badge.
				</p>
				{#each restartCommands as cmd (cmd.command)}
					<div class="flex items-center justify-between gap-3 rounded-[10px] border border-border px-3 py-2.5">
						<div class="min-w-0">
							<p class="text-xs font-semibold">{cmd.label}</p>
							<code class="break-all font-mono text-xs text-muted-foreground" dir="ltr">{cmd.command}</code>
							<p class="mt-0.5 text-[0.7rem] text-muted-foreground">{cmd.hint}</p>
						</div>
						<Button variant="ghost" size="xs" class="shrink-0" onclick={() => void copyCommand(String(cmd.command))} aria-label="Copy command">
							{#if copiedCmd === cmd.command}
								<Check class="size-3.5 text-success" />
								<span class="text-success">Copied ✓</span>
							{:else}
								<Copy class="size-3.5" />
								<span>Copy</span>
							{/if}
						</Button>
					</div>
				{/each}
			</div>
		</details>

		{#if recentFailed.length}
			<section class="surface overflow-hidden" aria-labelledby="recent-failures-title">
				<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
					<h2 id="recent-failures-title" class="mono-label text-muted-foreground">Recent failures</h2>
					<Button variant="ghost" size="xs" href="/failed">All</Button>
				</div>
				<ul class="divide-y divide-border">
					{#each recentFailed as j, i (j.id || `${j.created}-${j.type}-${i}`)}
						<li>
							<a href={`/jobs/${j.id}`} class="flex items-center gap-3 px-5 py-3 transition-colors hover:bg-muted/60">
								<span class="size-1.5 flex-none rounded-full bg-destructive" aria-hidden="true"></span>
								<Badge variant="secondary" class="shrink-0 bg-destructive/10 font-mono text-[0.6875rem] text-destructive" dir="ltr">{j.type}</Badge>
								<span class="min-w-0 flex-1 truncate text-xs text-muted-foreground">{j.errorMessage || "—"}</span>
								<span class="shrink-0 whitespace-nowrap text-[0.7rem] text-muted-foreground">{relTime(j.created)}</span>
							</a>
						</li>
					{/each}
				</ul>
			</section>
		{/if}
	</div>
{/if}

{#snippet workerRow(w: Record<string, any>)}
	<li class="flex flex-wrap items-center gap-x-4 gap-y-2 px-5 py-3.5">
		<span class="size-2 flex-none rounded-full {workerDot(String(w.status))}" aria-hidden="true"></span>
		<div class="min-w-0 flex-1">
			<p class="truncate font-mono text-xs font-medium {w.status === 'offline' ? 'text-muted-foreground' : ''}" dir="ltr" title={String(w.workerId || "")}>{w.workerId}</p>
			<p class="truncate text-[0.7rem] text-muted-foreground" dir="ltr">
				{w.hostname || "—"}{#if w.pid} · pid {w.pid}{/if}
			</p>
		</div>
		<div class="hidden w-28 flex-none sm:block">
			<p class="mono-label text-muted-foreground">Heartbeat</p>
			<p class="mt-0.5 text-xs {w.status === 'offline' ? 'text-muted-foreground' : 'text-foreground/80'}">
				{w.lastHeartbeatAt ? relTime(w.lastHeartbeatAt) : "never"}
			</p>
		</div>
		<div class="hidden w-24 flex-none md:block">
			<p class="mono-label text-muted-foreground">Jobs</p>
			<p class="mt-0.5 flex items-center gap-1 text-xs tabular-nums">
				<span class={toInt(w.runningJobs) ? "text-warning" : "text-muted-foreground"}>{toInt(w.runningJobs)}</span>
				<span class="text-muted-foreground/40" aria-hidden="true">/</span>
				<span class={toInt(w.completedJobs) ? "text-success" : "text-muted-foreground"}>{toInt(w.completedJobs)}</span>
				<span class="text-muted-foreground/40" aria-hidden="true">/</span>
				<span class={toInt(w.failedJobs) ? "text-destructive" : "text-muted-foreground"}>{toInt(w.failedJobs)}</span>
			</p>
		</div>
		<div class="hidden w-14 flex-none lg:block">
			<p class="mono-label text-muted-foreground">Slots</p>
			<p class="mt-0.5 text-xs tabular-nums text-muted-foreground">{w.maxConcurrentJobs || "—"}</p>
		</div>
		<div class="w-16 flex-none">
			<p class="mono-label text-muted-foreground">Ver</p>
			<p class="mt-0.5 font-mono text-xs text-muted-foreground" dir="ltr">{w.version || "—"}</p>
		</div>
		<div class="flex flex-none flex-wrap items-center justify-end gap-1.5">
			{#if w.status === "active"}
				<Badge variant="secondary" class="bg-success/12 text-success">Active</Badge>
			{:else if w.status === "stale"}
				<Badge variant="secondary" class="bg-warning/15 text-warning">Unknown</Badge>
			{:else}
				<Badge variant="secondary" class="bg-secondary text-secondary-foreground">Offline</Badge>
			{/if}
			{#if w.needs_restart}
				<Badge variant="secondary" class="bg-warning/15 text-warning" title="Worker version differs from the web version">Needs restart</Badge>
			{/if}
		</div>
	</li>
{/snippet}
