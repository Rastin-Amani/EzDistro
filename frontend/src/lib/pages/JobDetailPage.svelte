<script lang="ts">
	import { onDestroy } from "svelte";
	import { ArrowLeft, LoaderCircle } from "@lucide/svelte";
	import { Button } from "$lib/components/ui/button";
	import { Badge } from "$lib/components/ui/badge";
	import { Progress } from "$lib/components/ui/progress";
	import StatusBadge from "$lib/components/app/StatusBadge.svelte";
	import Empty from "$lib/components/app/Empty.svelte";
	import { act, getPage, getPartial } from "$lib/api";
	import { router } from "$lib/router.svelte";
	import { onRefresh, startLoading, stopLoading } from "$lib/store.svelte";
	import { confirmDialog } from "$lib/confirm.svelte";
	import { listOf, toInt, locDt, statusLabel } from "$lib/format";

	let { jobId }: { jobId: string } = $props();

	let ctx = $state<Record<string, any> | null>(null);
	let events = $state<Record<string, any>[]>([]);
	let loadError = $state("");
	let seq = 0;

	async function load(showSpinner = true) {
		const mySeq = ++seq;
		if (showSpinner) startLoading();
		try {
			const env = await getPage(`/jobs/${encodeURIComponent(jobId)}`);
			if (mySeq !== seq) return;
			if (env.kind === "template") {
				ctx = env.context ?? {};
				events = listOf(env.context?.events);
				loadError = "";
			} else if (env.kind === "error") {
				loadError = env.message || "Could not load this job.";
			} else if (env.kind === "not_found") {
				ctx = {};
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

	let job = $derived<Record<string, any> | null>(ctx?.job ?? null);
	let project = $derived<Record<string, any> | null>(ctx?.project ?? null);
	let isAdmin = $derived(Boolean(ctx?.is_admin));
	let active = $derived(
		Boolean(job && ["pending", "retrying", "running"].includes(String(job.status))),
	);

	async function pollEvents() {
		if (!job) return;
		const env = await getPartial(`/jobs/${encodeURIComponent(jobId)}/events`, true);
		if (env.kind === "template" && Array.isArray(env.context?.events)) {
			events = env.context.events;
		}
	}

	let timer: ReturnType<typeof setInterval> | null = null;
	$effect(() => {
		const isActive = active;
		if (timer) {
			clearInterval(timer);
			timer = null;
		}
		if (isActive) timer = setInterval(() => void pollEvents(), 5000);
	});
	onDestroy(() => {
		if (timer) clearInterval(timer);
	});

	async function retry() {
		if (!job) return;
		await act(`/jobs/${job.id}/retry`, {});
	}

	async function cancel() {
		if (!job) return;
		const ok = await confirmDialog({
			title: "Cancel this job?",
			description: "The job stops at the first opportunity.",
			confirmLabel: "Cancel",
			destructive: true,
		});
		if (!ok) return;
		await act(`/jobs/${job.id}/cancel`, {});
	}

	function metadataFor(e: Record<string, any>) {
		return e.metadata && Object.keys(e.metadata).length ? e.metadata : null;
	}
</script>

{#if loadError && !ctx}
	<div class="rounded-xl border border-destructive/25 bg-destructive/5 p-5 text-sm">
		<p class="font-semibold">{loadError}</p>
		<Button variant="outline" size="sm" class="mt-3" onclick={() => void load()}>Try again</Button>
	</div>
{:else if !ctx}
	<div class="animate-pulse-soft grid gap-4 lg:grid-cols-[19rem_minmax(0,1fr)]" aria-busy="true">
		<div class="h-96 rounded-xl border border-border bg-card"></div>
		<div class="h-96 rounded-xl border border-border bg-card"></div>
	</div>
{:else if !job}
	<section class="rounded-xl border border-border bg-card">
		<div class="flex flex-col items-center gap-3 p-8 text-center">
			<Empty title="Job not found or access denied" icon={false} />
			<Button size="sm" href="/jobs">Back to jobs</Button>
		</div>
	</section>
{:else}
	<div class="mb-5 flex flex-wrap items-start justify-between gap-x-4 gap-y-3 motion-safe:animate-rise">
		<div class="flex min-w-0 items-start gap-2.5">
			<Button variant="ghost" size="icon-sm" href="/jobs" class="mt-0.5 shrink-0" aria-label="Back">
				<ArrowLeft class="size-4 rtl:rotate-180" />
			</Button>
			<div class="min-w-0">
				<p class="mono-label text-muted-foreground">Task</p>
				<div class="mt-0.5 flex flex-wrap items-center gap-2">
					<h1 class="truncate font-mono text-base font-bold tracking-[-0.01em]" dir="ltr">
						{String(job.id || jobId).slice(0, 12)}
					</h1>
					<StatusBadge status={job.status} />
					<Badge variant="secondary" class="bg-secondary text-secondary-foreground">{job.type}</Badge>
				</div>
				{#if project}
					<p class="mt-1 truncate text-xs text-muted-foreground">{project.name}</p>
				{/if}
			</div>
		</div>
		<div class="flex items-center gap-2">
			{#if ["pending", "retrying", "running"].includes(String(job.status))}
				<Button variant="ghost" size="sm" class="text-warning hover:text-warning" onclick={() => void cancel()}>Cancel</Button>
			{:else if job.status === "failed"}
				<Button size="sm" onclick={() => void retry()}>Retry</Button>
			{/if}
		</div>
	</div>

	<div class="grid grid-cols-1 items-start gap-4 lg:grid-cols-[19rem_minmax(0,1fr)]">
		<aside class="flex min-w-0 flex-col gap-4">
			<section class="surface min-w-0 overflow-hidden">
				<div class="border-b border-border px-5 py-3.5">
					<h2 class="mono-label text-muted-foreground">Details</h2>
				</div>
				<dl class="flex flex-col gap-2 p-5 text-xs">
					<div class="flex items-baseline justify-between gap-3">
						<dt class="shrink-0 text-muted-foreground">ID</dt>
						<dd class="min-w-0 truncate font-mono text-foreground/80" dir="ltr">{job.id}</dd>
					</div>
					<div class="flex items-baseline justify-between gap-3">
						<dt class="shrink-0 text-muted-foreground">Type</dt>
						<dd class="min-w-0 truncate text-foreground/80">{job.type}</dd>
					</div>
					<div class="flex items-baseline justify-between gap-3">
						<dt class="shrink-0 text-muted-foreground">Entity</dt>
						<dd class="min-w-0 truncate text-end text-foreground/80">
							<span class="text-muted-foreground">{job.entityType || "—"}</span>
							<code class="font-mono">{job.entityId || "—"}</code>
						</dd>
					</div>
					<div class="flex items-baseline justify-between gap-3">
						<dt class="shrink-0 text-muted-foreground">Project</dt>
						<dd class="min-w-0 truncate text-end font-mono text-foreground/80">
							{String(job.project || "").slice(0, 8)}{#if project} — {project.name}{/if}
						</dd>
					</div>
					<div class="flex items-baseline justify-between gap-3">
						<dt class="shrink-0 text-muted-foreground">Attempts</dt>
						<dd class="font-semibold tabular-nums">{toInt(job.attempts)}/{toInt(job.maxAttempts, 3)}</dd>
					</div>
					<div class="flex items-baseline justify-between gap-3">
						<dt class="shrink-0 text-muted-foreground">Priority</dt>
						<dd class="tabular-nums text-foreground/80">{toInt(job.priority)}</dd>
					</div>
				</dl>
			</section>

			<section class="surface min-w-0 overflow-hidden">
				<div class="border-b border-border px-5 py-3.5">
					<h2 class="mono-label text-muted-foreground">Schedule</h2>
				</div>
				<dl class="flex flex-col gap-2 p-5 text-xs">
					<div class="flex items-baseline justify-between gap-3">
						<dt class="text-muted-foreground">Created</dt>
						<dd class="tabular-nums text-foreground/80">{locDt(job.created)}</dd>
					</div>
					<div class="flex items-baseline justify-between gap-3">
						<dt class="text-muted-foreground">Started</dt>
						<dd class="tabular-nums text-foreground/80">{job.startedAt ? locDt(job.startedAt) : "—"}</dd>
					</div>
					<div class="flex items-baseline justify-between gap-3">
						<dt class="text-muted-foreground">Finished</dt>
						<dd class="tabular-nums text-foreground/80">{job.finishedAt ? locDt(job.finishedAt) : "—"}</dd>
					</div>
					<div class="flex items-baseline justify-between gap-3">
						<dt class="text-muted-foreground">Ready since</dt>
						<dd class="tabular-nums text-foreground/80">{job.availableAt ? locDt(job.availableAt) : "—"}</dd>
					</div>
					{#if job.nextRetryAt}
						<div class="flex items-baseline justify-between gap-3">
							<dt class="text-muted-foreground">Next attempt</dt>
							<dd class="tabular-nums text-warning">{locDt(job.nextRetryAt)}</dd>
						</div>
					{/if}
				</dl>
			</section>

			<section class="surface min-w-0 overflow-hidden">
				<div class="border-b border-border px-5 py-3.5">
					<h2 class="mono-label text-muted-foreground">Progress</h2>
				</div>
				<div class="flex flex-col gap-2.5 p-5">
					<div class="flex items-baseline justify-between gap-2">
						<span class="text-xs text-muted-foreground">Completed</span>
						<span class="font-mono text-sm font-bold tabular-nums">{toInt(job.progress)}%</span>
					</div>
					<Progress value={toInt(job.progress)} max={100} aria-label="Job progress" />
					{#if job.stage}
						<p class="truncate font-mono text-xs text-muted-foreground" dir="ltr">{job.stage}</p>
					{/if}
					{#if job.progressMessage}
						<p class="text-xs leading-relaxed text-muted-foreground">{job.progressMessage}</p>
					{/if}
				</div>
			</section>

			<section class="surface min-w-0 overflow-hidden">
				<div class="border-b border-border px-5 py-3.5">
					<h2 class="mono-label text-muted-foreground">Run</h2>
				</div>
				<dl class="flex flex-col gap-2 p-5 text-xs">
					<div class="flex items-baseline justify-between gap-3">
						<dt class="text-muted-foreground">Worker</dt>
						<dd class="min-w-0 truncate font-mono text-foreground/80" dir="ltr">{job.lockedBy || "—"}</dd>
					</div>
					<div class="flex items-baseline justify-between gap-3">
						<dt class="text-muted-foreground">Locked by</dt>
						<dd class="tabular-nums text-foreground/80">{job.lockedAt ? locDt(job.lockedAt) : "—"}</dd>
					</div>
					<div class="flex items-baseline justify-between gap-3">
						<dt class="text-muted-foreground">Lease expiry</dt>
						<dd class="tabular-nums text-foreground/80">{job.leaseExpiresAt ? locDt(job.leaseExpiresAt) : "—"}</dd>
					</div>
					<div class="flex items-baseline justify-between gap-3">
						<dt class="text-muted-foreground">Heartbeat</dt>
						<dd class="tabular-nums text-foreground/80">{job.heartbeatAt ? locDt(job.heartbeatAt) : "—"}</dd>
					</div>
				</dl>
			</section>

			{#if job.errorCode}
				<section class="min-w-0 overflow-hidden rounded-xl border border-destructive/30 bg-card">
					<div class="border-b border-border px-5 py-3.5">
						<h2 class="mono-label text-destructive">Error</h2>
					</div>
					<div class="flex flex-col gap-2 p-5 text-xs">
						<p class="font-mono font-semibold text-destructive" dir="ltr">{job.errorCode}</p>
						<p class="leading-relaxed text-foreground/80">{job.errorMessage}</p>
						{#if isAdmin && job.errorDetails}
							<details>
								<summary class="cursor-pointer select-none text-xs text-destructive">Technical details (admin)</summary>
								<pre class="mt-2 max-h-60 overflow-auto rounded-[10px] border border-destructive/20 bg-destructive/5 p-2 font-mono" dir="ltr">{JSON.stringify(job.errorDetails, null, 2)}</pre>
							</details>
						{/if}
					</div>
				</section>
			{/if}
		</aside>

		<section class="surface min-w-0 overflow-hidden">
			<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
				<h2 class="mono-label text-muted-foreground">Timeline</h2>
				{#if active}
					<Badge variant="secondary" class="gap-1.5 bg-warning/15 text-warning">
						<LoaderCircle class="size-3 animate-spin" />
						Live
					</Badge>
				{/if}
			</div>
			<div class="p-5">
				<div id="job-timeline" class="flex flex-col gap-2 text-xs">
					{#each events as e, i (e.id || `${e.eventType}-${e.created}-${e.message}-${i}`)}
						<div class="flex items-start gap-3 rounded-[10px] border border-border px-3 py-2.5">
							<span class="mt-0.5 shrink-0">
								<StatusBadge
									status={e.eventType}
									label={statusLabel(String(e.eventType))}
									class="h-5 px-2 text-[0.6875rem]"
								/>
							</span>
							<div class="min-w-0 flex-1">
								<p class="break-words leading-relaxed text-foreground/80">{e.message}</p>
								{#if e.eventType === "provider_call" && e.metadata}
									<p class="mt-0.5 truncate font-mono text-[0.7rem] text-muted-foreground" dir="ltr">
										{e.metadata.provider}/{e.metadata.model} — {e.metadata.operation} — {e.metadata.latency_ms}ms{#if e.metadata.success} ✓{:else} ✗ {e.metadata.error_category}{/if}{#if e.metadata.retries} ({e.metadata.retries} retries){/if}{#if e.metadata.prompt_tokens !== null && e.metadata.prompt_tokens !== undefined} — {e.metadata.prompt_tokens}+{e.metadata.completion_tokens} tokens{/if}
									</p>
								{/if}
								{#if e.eventType === "job.retry_scheduled" && e.metadata}
									<p class="mt-0.5 text-[0.7rem] text-warning">
										Attempt {e.metadata.attempt}/{e.metadata.max_attempts} — delay {e.metadata.delay_seconds}s
									</p>
								{/if}
								{#if metadataFor(e) && !["provider_call", "job.retry_scheduled"].includes(String(e.eventType)) && isAdmin}
									<details class="mt-1">
										<summary class="cursor-pointer text-[0.7rem] text-muted-foreground">Data</summary>
										<pre class="mt-1 max-h-40 overflow-auto rounded-[10px] bg-muted/60 p-2 font-mono" dir="ltr">{JSON.stringify(e.metadata, null, 2)}</pre>
									</details>
								{/if}
							</div>
							<span class="shrink-0 whitespace-nowrap text-[0.7rem] tabular-nums text-muted-foreground">{locDt(e.created)}</span>
						</div>
					{:else}
						<p class="py-6 text-center text-xs text-muted-foreground">No events recorded.</p>
					{/each}
				</div>
			</div>
		</section>
	</div>
{/if}
