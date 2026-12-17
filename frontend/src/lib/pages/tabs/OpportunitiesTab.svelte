<script lang="ts">
	import { onDestroy } from "svelte";
	import { RefreshCw, Link2, Eye, Check, X, CircleAlert } from "@lucide/svelte";
	import { Button } from "$lib/components/ui/button";
	import { Input } from "$lib/components/ui/input";
	import { Badge } from "$lib/components/ui/badge";
	import Modal from "$lib/components/app/Modal.svelte";
	import SelectField from "$lib/components/app/SelectField.svelte";
	import StatusBadge from "$lib/components/app/StatusBadge.svelte";
	import Empty from "$lib/components/app/Empty.svelte";
	import { act, getPartial, isErrorEnvelope, runAction } from "$lib/api";
	import { emitRefresh } from "$lib/store.svelte";
	import { confirmDialog } from "$lib/confirm.svelte";
	import { listOf, locDt, locInt, toOptions } from "$lib/format";
	import { toast } from "svelte-sonner";

	let { ctx, projectId }: { ctx: Record<string, any>; projectId: string } = $props();

	let rows = $derived(listOf<Record<string, any>>(ctx.opportunity_rows));
	let summary = $derived<Record<string, any>>(ctx.opportunity_summary ?? {});
	let kindLabels = $derived<Record<string, string>>(ctx.opportunity_kind_labels ?? {});
	let gscConnected = $derived(Boolean(ctx.gsc_connected));
	let gscConfigured = $derived(Boolean(ctx.gsc_configured));
	let gscProperty = $derived(String(ctx.gsc_property || ""));
	let gscSites = $derived(listOf<Record<string, any>>(ctx.gsc_sites));
	let gscState = $derived<Record<string, any>>(ctx.gsc_state ?? {});
	let gscSchedule = $derived<Record<string, any> | null>(ctx.gsc_schedule ?? null);
	let gscHealth = $derived(String(ctx.gsc_health || "unknown"));

	let property = $state("");
	let scheduleEnabled = $state(false);
	let interval = $state("1440");
	let busy = $state("");

	$effect(() => {
		property = gscProperty;
		scheduleEnabled = Boolean(gscSchedule?.enabled);
		interval = String(gscSchedule?.intervalMinutes ?? 1440);
	});

	let propertyOptions = $derived.by(() => {
		const opts = toOptions(gscSites.map((s) => ({ value: String(s.siteUrl || ""), label: String(s.siteUrl || "") })));
		if (gscProperty && !opts.some((o) => o.value === gscProperty)) {
			opts.unshift({ value: gscProperty, label: gscProperty });
		}
		return opts;
	});

	async function run(kind: string, fn: () => Promise<any>) {
		if (busy) return;
		busy = kind;
		await fn();
		busy = "";
	}

	async function syncNow() {
		await act(`/projects/${projectId}/search-console/sync`, {});
	}
	async function saveProperty(e: SubmitEvent) {
		e.preventDefault();
		if (!property) {
			toast.error("Pick a Search Console property first.");
			return;
		}
		await act(`/projects/${projectId}/search-console/property`, { property });
	}
	async function refreshSites() {
		await act(`/projects/${projectId}/search-console/sites`, {});
	}
	async function disconnect() {
		const ok = await confirmDialog({ title: "Disconnect Search Console?", description: "The OAuth client stays saved.", confirmLabel: "Disconnect", destructive: true });
		if (!ok) return;
		await act(`/projects/${projectId}/search-console/disconnect`, {});
	}
	async function saveSchedule(e: SubmitEvent) {
		e.preventDefault();
		await act(`/projects/${projectId}/search-console/schedule`, {
			enabled: scheduleEnabled,
			interval_minutes: interval,
		});
	}

	// Selection
	let selected = $state<Set<string>>(new Set());
	let allSelected = $derived(rows.length > 0 && rows.every((r) => selected.has(String(r.id))));
	function toggle(id: string) {
		const next = new Set(selected);
		if (next.has(id)) next.delete(id);
		else next.add(id);
		selected = next;
	}
	function toggleAll() {
		if (allSelected) selected = new Set();
		else selected = new Set(rows.map((r) => String(r.id)));
	}

	async function bulk(action: string) {
		if (!selected.size) return;
		if (action === "apply") {
			const ok = await confirmDialog({ title: "Apply the stored proposals and push them to WordPress?", confirmLabel: "Apply & push" });
			if (!ok) return;
		}
		const env = await act(`/projects/${projectId}/opportunities/bulk`, {
			action,
			opportunity_ids: Array.from(selected).join(","),
		});
		if (!isErrorEnvelope(env)) selected = new Set();
	}

	async function perRow(row: Record<string, any>, action: "refresh" | "apply" | "dismiss") {
		if (action === "dismiss") {
			const ok = await confirmDialog({ title: "Dismiss this opportunity?", confirmLabel: "Dismiss", destructive: true });
			if (!ok) return;
		}
		await act(`/projects/${projectId}/opportunities/${row.id}/${action}`, {});
	}

	// Diff modal
	let diffOpen = $state(false);
	let diffCtx = $state<Record<string, any> | null>(null);
	let diffBusy = $state(false);

	async function openDiff(row: Record<string, any>) {
		diffCtx = { opportunity: row, proposal: row.proposal ?? {}, changes: [] };
		diffOpen = true;
		diffBusy = true;
		const env = await getPartial(`/projects/${projectId}/opportunities/${row.id}/diff`);
		diffBusy = false;
		if (env.kind === "template") diffCtx = env.context ?? {};
		else if (isErrorEnvelope(env)) diffOpen = false;
	}

	async function pushFromDiff() {
		const opp = diffCtx?.opportunity;
		if (!opp) return;
		const env = await act(`/projects/${projectId}/opportunities/${opp.id}/apply`, {});
		if (!isErrorEnvelope(env)) diffOpen = false;
	}

	function evidenceLine(row: Record<string, any>): string {
		const ev = row.evidence || {};
		switch (row.kind) {
			case "ctr_gap":
				return `CTR ${(Number(ev.ctr ?? 0) * 100).toFixed(2)}% at position ${Number(ev.position ?? 0).toFixed(1)} · ${locInt(ev.impressions)} impressions`;
			case "striking_distance":
				return `Position ${Number(ev.position ?? 0).toFixed(1)} · ${locInt(ev.impressions)} impressions · ${locInt(ev.clicks)} clicks`;
			case "query_mismatch":
				return `“${ev.query ?? ""}” · ${locInt(ev.queryImpressions)} impressions`;
			case "decay":
				return `Clicks ${locInt(ev.priorClicks)} → ${locInt(ev.clicks)} · impressions held within ${Math.round(Number(ev.impressionDrift ?? 0) * 100)}%`;
			case "cannibalization":
				return `“${ev.query ?? ""}” · ${listOf(ev.competitors).length} pages`;
			default:
				return "Search Console evidence in the opportunity detail";
		}
	}

	function sevClass(sev: string): string {
		if (sev === "high") return "bg-destructive/10 text-destructive";
		if (sev === "medium") return "bg-warning/15 text-warning";
		return "bg-secondary text-secondary-foreground";
	}
</script>

<div class="mb-5 flex flex-wrap items-end justify-between gap-x-4 gap-y-2">
	<div class="min-w-0">
		<h2 class="text-xl font-bold tracking-[-0.02em]">Refresh opportunities</h2>
		<p class="mt-1 max-w-2xl text-sm leading-relaxed text-muted-foreground">
			Search Console evidence decides which live pages deserve work. The numbers are Google’s; the thresholds are ours and every expected CTR is labelled an internal heuristic.
		</p>
	</div>
	{#if gscConnected}
		<Button size="sm" onclick={syncNow} disabled={busy === "sync"}>
			<RefreshCw class={`size-3.5 ${busy === "sync" ? "animate-spin" : ""}`} />
			Sync now
		</Button>
	{/if}
</div>

<!-- Connection card -->
<section class="surface mb-4 overflow-hidden">
	<div class="flex flex-wrap items-center justify-between gap-2 border-b border-border px-5 py-3.5">
		<div class="flex items-center gap-2">
			<h3 class="text-sm font-semibold">Search Console</h3>
			<Badge variant="secondary" class={gscHealth === "healthy" ? "bg-success/12 text-success" : gscHealth === "unhealthy" ? "bg-destructive/10 text-destructive" : gscHealth === "degraded" ? "bg-warning/15 text-warning" : ""}>
				{gscHealth === "healthy" ? "Healthy" : gscHealth === "unhealthy" ? "Unhealthy" : gscHealth === "degraded" ? "Degraded" : "Unknown"}
			</Badge>
			{#if gscConnected}<Badge variant="secondary" class="bg-success/12 text-success">Connected</Badge>{/if}
		</div>
		<Button variant="ghost" size="sm" href={`/projects/${projectId}?tab=integrations`}>Connections</Button>
	</div>
	<div class="p-5">
		{#if !gscConfigured}
			<div class="flex flex-col gap-2 text-sm">
				<p class="font-medium">No Search Console OAuth client for this project yet.</p>
				<p class="max-w-2xl text-xs leading-relaxed text-muted-foreground">
					Create an OAuth client in Google Cloud, enable the Search Console API, and register the redirect URI
					<code class="px-1 py-0.5 font-mono text-[0.7rem]">https://app.ezdistro.space/integrations/search-console/callback</code>
					exactly as written. Then add the client ID and secret under Connections → Search Console.
				</p>
				<Button size="sm" class="self-start" href={`/projects/${projectId}?tab=integrations`}>Add the connection</Button>
			</div>
		{:else if !gscConnected}
			<div class="flex flex-col gap-2 text-sm">
				<p class="font-medium">The OAuth client is saved; the Google account is not connected.</p>
				<p class="text-xs text-muted-foreground">Scope requested: read-only webmasters access. The refresh token is encrypted at rest.</p>
				<a class="inline-flex h-9 w-fit items-center rounded-[10px] bg-primary px-3 text-sm font-medium text-primary-foreground" href={`/projects/${projectId}/search-console/connect`}>Connect Search Console</a>
			</div>
		{:else}
			<div class="grid grid-cols-1 gap-4 lg:grid-cols-2">
				<form class="flex flex-col gap-2" onsubmit={saveProperty}>
					<span class="text-xs font-medium">Property</span>
					<SelectField value={property} options={propertyOptions} onchange={(v) => (property = v)} />
					<div class="flex flex-wrap gap-2">
						<Button size="sm" type="submit" disabled={busy === "property"}>Save property</Button>
						<Button variant="ghost" size="sm" type="button" onclick={refreshSites} disabled={busy === "sites"}>Refresh properties</Button>
						<Button variant="ghost" size="sm" type="button" class="text-destructive hover:text-destructive" onclick={disconnect}>Disconnect</Button>
					</div>
				</form>
				<form class="flex flex-col gap-2" onsubmit={saveSchedule}>
					<span class="text-xs font-medium">Daily sync</span>
					<div class="flex items-center gap-2">
						<input type="checkbox" class="size-4 accent-primary" bind:checked={scheduleEnabled} aria-label="Daily sync enabled" />
						<Input type="number" min="60" step="60" class="h-9 w-28" bind:value={interval} aria-label="Interval (minutes)" />
						<span class="text-xs text-muted-foreground">minutes</span>
						<Button variant="ghost" size="sm" type="submit" class="ms-auto">Save</Button>
					</div>
					<p class="text-xs leading-relaxed text-muted-foreground">
						{#if gscState.lastSyncAt}
							Last sync {locDt(gscState.lastSyncAt)} · {gscState.rows || 0} rows.
						{:else}
							No sync yet.
						{/if}
						{#if gscState.lastError}<span class="text-destructive"> {gscState.lastError}</span>{/if}
					</p>
				</form>
			</div>
			<p class="mt-3 border-t border-border pt-3 text-xs leading-relaxed text-muted-foreground">
				Search Console returns its top rows only, lags 2–3 days and has a per-site quota. The sync reads the last 28 complete days, ending three days ago. Missing rows are missing data, never zero demand.
			</p>
		{/if}
	</div>
</section>

{#if rows.length}
	<div class="mb-3 flex flex-wrap items-center gap-2 text-xs">
		<Badge variant="secondary" class="bg-info/10 text-info">{summary.open ?? 0} open</Badge>
		{#each Object.entries(summary.byKind ?? {}) as [kind, count] (kind)}
			<Badge variant="secondary">{kindLabels[kind] ?? kind} <span class="ms-1 tabular-nums">{count}</span></Badge>
		{/each}
	</div>

	{#if selected.size}
		<div class="mb-3 flex flex-wrap items-center gap-2 rounded-[10px] border border-primary/20 bg-primary/5 px-3 py-2 text-xs font-medium text-primary">
			<span>{selected.size} selected —</span>
			<Button size="sm" onclick={() => bulk("apply")}>Approve &amp; push</Button>
			<Button variant="ghost" size="sm" onclick={() => bulk("refresh")}>Create proposals</Button>
			<Button variant="ghost" size="sm" class="text-warning hover:text-warning" onclick={() => bulk("dismiss")}>Dismiss</Button>
		</div>
	{/if}

	<section class="surface overflow-hidden">
		<div class="overflow-x-auto">
			<table class="w-full text-sm">
				<thead class="border-b border-border bg-muted/40 text-left text-[0.7rem] uppercase tracking-[0.073em] text-muted-foreground">
					<tr>
						<th class="w-8 px-3 py-2"><input type="checkbox" class="size-4 accent-primary" checked={allSelected} onchange={toggleAll} aria-label="Select all opportunities" /></th>
						<th class="px-3 py-2 font-medium">Page</th>
						<th class="px-3 py-2 font-medium">Evidence</th>
						<th class="px-3 py-2 font-medium">Severity</th>
						<th class="px-3 py-2 font-medium">Status</th>
						<th class="px-3 py-2 text-end font-medium">Refresh</th>
					</tr>
				</thead>
				<tbody class="divide-y divide-border">
					{#each rows as row (row.id)}
						<tr class="align-top transition-colors hover:bg-muted/30">
							<td class="px-3 py-2.5"><input type="checkbox" class="size-4 accent-primary" checked={selected.has(String(row.id))} onchange={() => toggle(String(row.id))} aria-label="Select opportunity" /></td>
							<td class="max-w-64 px-3 py-2.5">
								<p class="truncate font-medium">{row.articleTitle || row.article}</p>
								{#if row.articleUrl}
									<a href={row.articleUrl} target="_blank" rel="noopener" dir="ltr" class="block truncate text-xs text-muted-foreground hover:text-primary">{row.articleUrl}</a>
								{/if}
							</td>
							<td class="max-w-80 px-3 py-2.5">
								<p class="text-xs font-medium">{row.kindLabel}</p>
								<p class="mt-0.5 text-xs leading-relaxed text-muted-foreground">{evidenceLine(row)}</p>
							</td>
							<td class="px-3 py-2.5">
								<Badge variant="secondary" class={sevClass(String(row.severity))}>{row.severity ?? "—"}</Badge>
							</td>
							<td class="px-3 py-2.5">
								<StatusBadge status={row.status} />
								{#if row.verification?.verified}
									<Badge variant="secondary" class="ms-1 bg-success/12 text-success">verified</Badge>
								{:else if row.verification?.missing?.length}
									<Badge variant="secondary" class="ms-1 bg-warning/15 text-warning">missing {row.verification.missing.length}</Badge>
								{:else if row.proposalNoChange}
									<span class="ms-1 text-xs text-muted-foreground">no evidence-backed change</span>
								{:else if row.proposalApplied}
									<Badge variant="secondary" class="ms-1 bg-info/10 text-info">pushed</Badge>
								{:else if row.proposalReady}
									<Badge variant="secondary" class="ms-1 bg-info/10 text-info">proposal ready</Badge>
								{/if}
							</td>
							<td class="whitespace-nowrap px-3 py-2.5 text-end">
								<div class="flex items-center justify-end gap-1">
									{#if row.proposalReady}
										<Button variant="ghost" size="sm" onclick={() => openDiff(row)}>Diff</Button>
									{/if}
									{#if row.proposalApplied}
										<Button size="sm" onclick={() => perRow(row, "apply")}>Push</Button>
									{:else}
										<Button variant="ghost" size="sm" onclick={() => perRow(row, "refresh")}>Create</Button>
									{/if}
									<Button variant="ghost" size="sm" class="px-2 text-warning hover:text-warning" onclick={() => perRow(row, "dismiss")} aria-label="Dismiss">×</Button>
								</div>
							</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	</section>
{:else}
	<section class="surface">
		<div class="flex flex-col items-center justify-center gap-2 px-5 py-12 text-center">
			<Empty compact icon={false} title="No open opportunities yet." hint="Sync Search Console to get evidence-backed refresh candidates. Until a real query or click pattern says otherwise, the honest answer is: nothing to refresh." />
			{#if gscConnected}
				<Button size="sm" onclick={syncNow} disabled={busy === "sync"}>Sync now</Button>
			{/if}
		</div>
	</section>
{/if}

<Modal bind:open={diffOpen} title="Refresh diff" description="Review the proposed section changes before pushing." class="sm:max-w-3xl">
	{#if diffCtx}
		<div class="flex flex-col gap-3 text-sm">
			<div class="rounded-[10px] border border-border bg-muted/40 p-3">
				<p class="text-xs font-medium">Evidence</p>
				<p class="mt-1 text-xs leading-relaxed text-muted-foreground">
					{diffCtx.opportunity?.kindLabel ?? diffCtx.opportunity?.kind ?? "Opportunity"} ·
					{diffCtx.opportunity?.severity ?? ""} ·
					{diffCtx.opportunity?.evidence?.period?.start ?? ""} → {diffCtx.opportunity?.evidence?.period?.end ?? ""}
				</p>
				{#if diffCtx.proposal?.notes}
					<p class="mt-2 text-xs leading-relaxed">{diffCtx.proposal.notes}</p>
				{/if}
			</div>
			{#if diffBusy}
				<div class="animate-pulse-soft space-y-2">
					<div class="h-16 rounded-[10px] bg-muted"></div>
					<div class="h-24 rounded-[10px] bg-muted"></div>
				</div>
			{:else}
				{#if diffCtx.titleAfter && diffCtx.titleAfter !== diffCtx.titleBefore}
					<div class="rounded-[10px] border border-border p-3">
						<p class="text-xs font-medium">Title</p>
						<p class="mt-1 text-xs text-muted-foreground line-through">{diffCtx.titleBefore}</p>
						<p class="text-sm">{diffCtx.titleAfter}</p>
					</div>
				{/if}
				{#if diffCtx.metaAfter && diffCtx.metaAfter !== diffCtx.metaBefore}
					<div class="rounded-[10px] border border-border p-3">
						<p class="text-xs font-medium">Meta description</p>
						<p class="mt-1 text-xs text-muted-foreground line-through">{diffCtx.metaBefore || "—"}</p>
						<p class="text-sm">{diffCtx.metaAfter}</p>
					</div>
				{/if}
				{#each listOf<Record<string, any>>(diffCtx.changes) as change, i (i)}
					<div class="rounded-[10px] border border-border p-3">
						<div class="flex flex-wrap items-center gap-2">
							<p class="text-xs font-medium">{change.heading || change.key}</p>
							<Badge variant="secondary" class={change.isNew ? "bg-info/10 text-info" : ""}>{change.isNew ? "new section" : "changed"}</Badge>
						</div>
						{#if change.before && !change.isNew}
							<p class="mt-2 max-h-32 overflow-y-auto whitespace-pre-wrap text-xs leading-relaxed text-muted-foreground line-through">{String(change.before).slice(0, 1200)}</p>
						{/if}
						<p class="mt-2 max-h-48 overflow-y-auto whitespace-pre-wrap text-xs leading-relaxed">{String(change.after ?? "").slice(0, 2400)}</p>
					</div>
				{/each}
				{#if !listOf(diffCtx.changes).length}
					<p class="text-xs text-muted-foreground">No section changes were proposed.</p>
				{/if}
			{/if}
		</div>
	{/if}
	{#snippet footer()}
		<Button variant="outline" size="sm" onclick={() => (diffOpen = false)}>Close</Button>
		<Button size="sm" onclick={pushFromDiff} disabled={diffBusy}>
			{diffCtx?.proposal?.appliedAt ? "Push refresh" : "Apply & push"}
		</Button>
	{/snippet}
</Modal>
