<script lang="ts">
	import { onDestroy } from "svelte";
	import { Button } from "$lib/components/ui/button";
	import PageHeader from "$lib/components/app/PageHeader.svelte";
	import StatusBadge from "$lib/components/app/StatusBadge.svelte";
	import Empty from "$lib/components/app/Empty.svelte";
	import { getPage } from "$lib/api";
	import { router } from "$lib/router.svelte";
	import { onRefresh, setShellContext, startLoading, stopLoading } from "$lib/store.svelte";
	import { listOf, locDt, statusLabel } from "$lib/format";

	let ctx = $state<Record<string, any> | null>(null);
	let loadError = $state("");
	let seq = 0;

	async function load(showSpinner = true) {
		const mySeq = ++seq;
		if (showSpinner) startLoading();
		try {
			const env = await getPage("/logs" + router.search);
			if (mySeq !== seq) return;
			if (env.kind === "template") {
				ctx = env.context ?? {};
				setShellContext(ctx);
				loadError = "";
			} else if (env.kind === "error") {
				loadError = env.message || "Could not load events.";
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

	let events = $derived(listOf<Record<string, any>>(ctx?.events));
	let levelFilter = $derived(String(ctx?.level_filter ?? ""));
	let feedError = $derived(String(ctx?.load_error ?? ""));

	const levels = ["info", "warning", "error"];

	function toneOf(eventType: string): "error" | "warning" | "success" | "neutral" {
		if (eventType.includes("error") || eventType === "error") return "error";
		if (eventType.includes("retry") || eventType.includes("cancel") || eventType === "warning")
			return "warning";
		if (eventType.includes("completed") || eventType === "info") return "success";
		return "neutral";
	}

	function dotClass(eventType: string): string {
		const tone = toneOf(eventType);
		if (tone === "error") return "bg-destructive";
		if (tone === "warning") return "bg-warning";
		if (tone === "success") return "bg-success";
		return "bg-primary";
	}

	function retryHref(): string {
		return `/logs${levelFilter ? `?level=${encodeURIComponent(levelFilter)}` : ""}`;
	}
</script>

<PageHeader title="Events" subtitle="System and job event history across every project you can access." eyebrow="Monitoring">
	<Button variant="ghost" size="sm" href="/jobs">All jobs</Button>
</PageHeader>

{#if (loadError || feedError) && !ctx}
	<div class="rounded-xl border border-destructive/25 bg-destructive/5 p-5 text-sm">
		<p class="font-semibold">{loadError || feedError}</p>
		<Button variant="outline" size="sm" class="mt-3" onclick={() => void load()}>Try again</Button>
	</div>
{:else if !ctx}
	<div class="animate-pulse-soft space-y-4" aria-busy="true">
		<div class="h-8 w-64 rounded-lg bg-muted"></div>
		<div class="h-96 rounded-xl border border-border bg-card"></div>
	</div>
{:else}
	<div class="mb-5 flex flex-wrap items-center justify-between gap-3">
		<div class="flex items-center gap-1 rounded-[10px] border border-border p-0.5" role="group" aria-label="Filter by level">
			<a
				href="/logs"
				aria-current={!levelFilter ? "true" : "false"}
				class={`rounded-lg px-2.5 py-1 text-xs font-medium transition-colors ${!levelFilter ? "bg-muted text-foreground" : "text-muted-foreground hover:text-foreground"}`}
			>All</a>
			{#each levels as level (level)}
				<a
					href={`/logs?level=${level}`}
					aria-current={levelFilter === level ? "true" : "false"}
					class={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-xs font-medium transition-colors ${levelFilter === level ? "bg-muted text-foreground" : "text-muted-foreground hover:text-foreground"}`}
				>
					<span
						class={`size-1.5 rounded-full ${level === "info" ? "bg-primary" : level === "warning" ? "bg-warning" : "bg-destructive"}`}
						aria-hidden="true"
					></span>
					{statusLabel(level)}
				</a>
			{/each}
		</div>
		<p class="text-xs tabular-nums text-muted-foreground">
			{events.length} events{#if levelFilter} · filtered{/if}
		</p>
	</div>

	{#if feedError}
		<div class="mb-4 rounded-xl border border-destructive/30 bg-destructive/5 p-5">
			<div class="flex flex-wrap items-center justify-between gap-3">
				<div class="min-w-0">
					<p class="font-semibold text-destructive">Could not load events</p>
					<p class="mt-1 text-sm leading-relaxed text-muted-foreground">
						The event feed could not be reached. This is usually a temporary connection problem — your filters are kept.
					</p>
				</div>
				<Button size="sm" href={retryHref()} class="shrink-0">Try again</Button>
			</div>
		</div>
	{/if}

	{#if events.length}
		<section class="surface overflow-hidden" aria-labelledby="events-title">
			<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
				<h2 id="events-title" class="mono-label text-muted-foreground">Activity</h2>
				<span class="text-xs text-muted-foreground">Newest first</span>
			</div>
			<ul class="divide-y divide-border" aria-live="polite">
				{#each events as e, i (e.id || `${e.created}-${e.eventType}-${e.message}-${i}`)}
					{@const eventType = String(e.eventType || "")}
					{@const metadata = e.metadata && Object.keys(e.metadata).length ? e.metadata : null}
					<li class="flex flex-wrap items-start gap-x-4 gap-y-2 px-5 py-3.5 transition-colors hover:bg-muted/40">
						<span class={`mt-1.5 size-1.5 flex-none rounded-full ${dotClass(eventType)}`} aria-hidden="true"></span>

						<div class="min-w-0 flex-1">
							<div class="flex flex-wrap items-center gap-x-2 gap-y-1">
								<StatusBadge status={eventType} label={statusLabel(eventType)} class="h-5 px-2 text-[0.6875rem]" />
								<p class="min-w-0 break-words text-sm leading-relaxed text-foreground/80">{e.message || "—"}</p>
							</div>
							{#if e.project || e.job}
								<p class="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[0.7rem] text-muted-foreground">
									{#if e.project}
										<a href={`/projects/${e.project}`} class="inline-flex items-center gap-1 hover:text-primary">
											<span class="uppercase tracking-[0.073em]">Website</span>
											<span class="font-mono" dir="ltr">{String(e.project).slice(0, 8)}</span>
										</a>
									{/if}
									{#if e.job}
										<a href={`/jobs/${e.job}`} class="inline-flex items-center gap-1 hover:text-primary">
											<span class="uppercase tracking-[0.073em]">Job</span>
											<span class="font-mono" dir="ltr">{String(e.job).slice(0, 8)}</span>
										</a>
									{/if}
								</p>
							{/if}
						</div>

						<div class="flex flex-none items-center gap-2">
							{#if metadata}
								<details class="relative">
									<summary class="cursor-pointer list-none rounded-[8px] px-2 py-1 text-xs font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-foreground [&::-webkit-details-marker]:hidden">Data</summary>
									<div class="absolute end-0 z-30 mt-1 max-h-60 w-80 max-w-[calc(100vw-2rem)] overflow-auto rounded-xl border border-border bg-popover p-3 font-mono text-xs text-popover-foreground shadow-xl">
										<pre class="whitespace-pre-wrap break-words">{JSON.stringify(metadata, null, 2)}</pre>
									</div>
								</details>
							{/if}
							<span class="whitespace-nowrap text-[0.7rem] tabular-nums text-muted-foreground">{locDt(e.created)}</span>
						</div>
					</li>
				{/each}
			</ul>
		</section>
	{:else if !feedError}
		<section class="rounded-xl border border-border bg-card">
			<div class="p-4">
				<Empty title="No events recorded" hint="Job activity, provider errors and configuration changes will appear here." />
			</div>
		</section>
	{/if}
{/if}
