<script lang="ts">
	import { ShieldCheck, Wrench, RotateCcw, ChevronDown } from "@lucide/svelte";
	import { Button } from "$lib/components/ui/button";
	import { Badge } from "$lib/components/ui/badge";
	import StatusBadge from "$lib/components/app/StatusBadge.svelte";
	import Empty from "$lib/components/app/Empty.svelte";
	import { act, getPartial, isErrorEnvelope } from "$lib/api";
	import { navigate } from "$lib/router.svelte";
	import { confirmDialog } from "$lib/confirm.svelte";
	import { listOf, locDt, locInt } from "$lib/format";

	let { ctx, projectId }: { ctx: Record<string, any>; projectId: string } = $props();

	let rows = $derived(listOf<Record<string, any>>(ctx.link_rows));
	let summary = $derived<Record<string, any>>(ctx.link_summary ?? {});
	let filter = $derived(String(ctx.link_filter || ""));
	let fixes = $derived(listOf<Record<string, any>>(ctx.link_fixes));

	const FILTERS = [
		{ value: "", label: "All" },
		{ value: "issues", label: "With issues" },
		{ value: "unverified", label: "Unverified" },
		{ value: "stale", label: "Stale audit" },
	];

	const cards = $derived([
		{ label: "Published", value: locInt(summary.published ?? 0), tone: "" },
		{ label: "Audited", value: locInt(summary.audited ?? 0), tone: "" },
		{ label: "Contextual coverage", value: `${summary.coveragePct ?? 0}%`, tone: "" },
		{ label: "Related-only links", value: locInt(summary.related ?? 0), tone: "" },
		{ label: "Dead links", value: locInt(summary.dead ?? 0), tone: Number(summary.dead) ? "text-destructive" : "" },
		{ label: "Unverified writes", value: locInt(summary.unverified ?? 0), tone: Number(summary.unverified) ? "text-warning" : "" },
	]);

	let busy = $state("");
	async function audit(extra: Record<string, any> = {}) {
		busy = "audit";
		await act(`/projects/${projectId}/links/audit`, extra);
		busy = "";
	}
	async function repair(extra: Record<string, any> = {}) {
		busy = "repair";
		await act(`/projects/${projectId}/links/repair`, extra);
		busy = "";
	}

	function setFilter(value: string) {
		navigate(`/projects/${projectId}?tab=links${value ? `&status=${encodeURIComponent(value)}` : ""}`);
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
	async function bulkAudit() {
		if (!selected.size) return;
		await audit({ article_ids: Array.from(selected).join(",") });
	}
	async function bulkRepair() {
		if (!selected.size) return;
		const ok = await confirmDialog({ title: "Apply the planned fixes?", description: "Apply the planned link fixes to the selected articles? A revision is saved first.", confirmLabel: "Apply fixes" });
		if (!ok) return;
		await repair({ article_ids: Array.from(selected).join(",") });
	}

	// Fix detail expansion
	let fixDetail = $state<Record<string, { open: boolean; loading: boolean; ctx: Record<string, any> | null }>>({});

	async function loadFix(fixId: string) {
		fixDetail = { ...fixDetail, [fixId]: { open: !fixDetail[fixId]?.open, loading: true, ctx: fixDetail[fixId]?.ctx ?? null } };
		if (!fixDetail[fixId].open) return;
		const env = await getPartial(`/projects/${projectId}/links/fixes/${fixId}`);
		if (env.kind === "template") {
			fixDetail = { ...fixDetail, [fixId]: { open: true, loading: false, ctx: env.context ?? {} } };
		} else {
			fixDetail = { ...fixDetail, [fixId]: { open: true, loading: false, ctx: null } };
		}
	}

	async function rollback(fixId: string) {
		const ok = await confirmDialog({ title: "Roll back this repair?", description: "Roll back this repair and republish the previous article body?", confirmLabel: "Roll back", destructive: true });
		if (!ok) return;
		const env = await act(`/projects/${projectId}/links/fixes/${fixId}/rollback`, {});
		if (!isErrorEnvelope(env)) {
			fixDetail = {};
		}
	}
</script>

<div class="mb-4 flex flex-wrap items-end justify-between gap-x-4 gap-y-2">
	<div class="min-w-0">
		<h2 class="text-xl font-bold tracking-[-0.02em]">Internal links</h2>
		<p class="mt-1 max-w-2xl text-sm leading-relaxed text-muted-foreground">
			Contextual internal links in the body text. A link in a trailing Related list is not a contextual link.
		</p>
	</div>
</div>

<section class="mb-4 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
	{#each cards as card (card.label)}
		<div class="surface min-w-0 p-4">
			<p class="mono-label text-[0.65rem] text-muted-foreground">{card.label}</p>
			<p class={`mt-1 text-2xl font-extrabold tabular-nums ${card.tone}`}>{card.value}</p>
		</div>
	{/each}
</section>

<section class="surface mb-4 overflow-hidden">
	<div class="flex flex-wrap items-center justify-between gap-3 p-4">
		<div class="flex flex-wrap items-center gap-2">
			<Button size="sm" onclick={() => audit()} disabled={busy === "audit"}>
				<ShieldCheck class="size-4" />
				Audit published articles
			</Button>
			<Button variant="ghost" size="sm" onclick={() => audit({ http_check: true })} disabled={busy === "audit"}>Audit + confirm 404s</Button>
			<Button variant="ghost" size="sm" onclick={() => repair()} disabled={busy === "repair"}>
				<Wrench class="size-4" />
				Apply planned fixes
			</Button>
		</div>
		<div class="flex flex-wrap items-center gap-1.5 text-xs">
			{#each FILTERS as f (f.value)}
				<button
					type="button"
					class={`rounded-[8px] px-2.5 py-1.5 font-medium transition-colors ${filter === f.value ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-muted hover:text-foreground"}`}
					onclick={() => setFilter(f.value)}
				>
					{f.label}
				</button>
			{/each}
		</div>
	</div>
	<p class="border-t border-border px-4 py-2.5 text-xs leading-relaxed text-muted-foreground">
		A fix is only marked verified after WordPress returns the page and the new links are actually in it. Deterministic fixes (dead, duplicate, heading, over-density) are text-preserving; anything needing new prose is left for review.
	</p>
</section>

{#if selected.size}
	<div class="mb-3 flex items-center gap-2 rounded-[10px] border border-primary/20 bg-primary/5 px-3 py-2 text-xs font-medium text-primary">
		<span>{selected.size} selected —</span>
		<Button size="sm" onclick={bulkAudit}>Audit</Button>
		<Button variant="ghost" size="sm" onclick={bulkRepair}>Apply planned fixes</Button>
	</div>
{/if}

{#if fixes.length}
	<section class="surface mb-4 overflow-hidden">
		<div class="border-b border-border px-4 py-3">
			<h3 class="mono-label text-muted-foreground">Fixes needing attention</h3>
		</div>
		<ul class="divide-y divide-border">
			{#each fixes as fix (fix.id)}
				<li class="px-4 py-2.5">
					<div class="flex flex-wrap items-center justify-between gap-2">
						<div class="min-w-0">
							<button type="button" class="text-left text-sm font-medium text-primary hover:underline" onclick={() => loadFix(String(fix.id))}>{fix.id}</button>
							<Badge variant="secondary" class="ms-2 align-middle"><StatusBadge status={fix.status} /></Badge>
							{#if fix.reason}<p class="mt-0.5 max-w-xl truncate text-xs text-muted-foreground">{fix.reason}</p>{/if}
						</div>
						{#if fix.status === "planned"}
							<Button size="sm" onclick={() => repair({ fix_ids: String(fix.id) })} disabled={busy === "repair"}>Apply</Button>
						{/if}
					</div>
					{#if fixDetail[fix.id]?.open}
						<div class="mt-2 rounded-[10px] border border-border bg-muted/40 p-3">
							{#if fixDetail[fix.id].loading}
								<div class="h-16 animate-pulse-soft rounded bg-muted"></div>
							{:else if fixDetail[fix.id].ctx}
								{@const d = fixDetail[fix.id].ctx!}
								<div class="mb-2 flex flex-wrap items-center gap-2">
									<StatusBadge status={d.fix?.status} />
									<span class="text-xs text-muted-foreground">{listOf(d.operations).length} operation(s) · {listOf(d.issues).length} issue(s)</span>
									{#if d.fix?.beforeHash}<span class="truncate font-mono text-[0.65rem] text-muted-foreground">{String(d.fix.beforeHash).slice(0, 12)}</span>{/if}
								</div>
								{#if d.fix?.reason}<p class="mb-2 text-xs leading-relaxed text-muted-foreground">{d.fix.reason}</p>{/if}
								{#if listOf(d.missing).length}
									<div class="mb-2 rounded-[8px] border border-warning/40 bg-warning/10 p-2">
										<p class="text-xs font-semibold text-warning">WordPress kept fewer links than planned:</p>
										<ul class="mt-1 list-disc ps-5 text-xs text-muted-foreground">
											{#each listOf<Record<string, any>>(d.missing) as item, i (i)}
												<li><span class="font-mono">{item.href}</span> — {item.anchor}</li>
											{/each}
										</ul>
									</div>
								{/if}
								{#each listOf<Record<string, any>>(d.diffs) as diff, i (i)}
									<div class="mb-2 rounded-[8px] border border-border bg-card p-2">
										<p class="mono-label text-[0.65rem] text-muted-foreground">Paragraph {Number(diff.paragraphIndex) + 1}</p>
										<p class="mt-1 text-xs leading-relaxed text-muted-foreground">{diff.before}</p>
										{#if diff.after && diff.after !== diff.before}
											<p class="mt-1 text-xs leading-relaxed">{diff.after}</p>
										{/if}
									</div>
								{/each}
								{#if listOf(d.issues).length}
									<details class="mb-2">
										<summary class="cursor-pointer text-xs font-semibold text-muted-foreground">Reported issues (not all are auto-fixable)</summary>
										<ul class="mt-1 flex flex-col gap-1">
											{#each listOf<Record<string, any>>(d.issues) as issue, i (i)}
												<li class="text-xs leading-relaxed">
													<Badge variant="secondary" class="mr-1 text-[0.65rem]">{issue.code}</Badge>
													{issue.message}{#if issue.anchor} <span class="text-muted-foreground">“{issue.anchor}”</span>{/if}
												</li>
											{/each}
										</ul>
									</details>
								{/if}
								{#if ["applied", "unverified", "verified"].includes(String(d.fix?.status))}
									<Button variant="ghost" size="sm" class="text-warning hover:text-warning" onclick={() => rollback(String(d.fix?.id))}>
										<RotateCcw class="size-3.5" />
										Roll back
									</Button>
								{/if}
							{:else}
								<p class="text-xs text-destructive">Link fix not found.</p>
							{/if}
						</div>
					{/if}
				</li>
			{/each}
		</ul>
	</section>
{/if}

<section class="surface overflow-hidden">
	<div class="border-b border-border px-4 py-3">
		<h3 class="mono-label text-muted-foreground">Published articles</h3>
	</div>
	{#if rows.length}
		<div class="overflow-x-auto">
			<table class="w-full text-sm">
				<thead class="border-b border-border bg-muted/40 text-left text-[0.7rem] uppercase tracking-[0.073em] text-muted-foreground">
					<tr>
						<th class="w-8 px-3 py-2"><input type="checkbox" class="size-4 accent-primary" checked={allSelected} onchange={toggleAll} aria-label="Select all articles" /></th>
						<th class="px-3 py-2 font-medium">Article</th>
						<th class="px-3 py-2 text-end font-medium">Inline</th>
						<th class="px-3 py-2 text-end font-medium">Related-only</th>
						<th class="px-3 py-2 text-end font-medium">Dead</th>
						<th class="px-3 py-2 text-end font-medium">Issues</th>
						<th class="px-3 py-2 font-medium">Latest fix</th>
						<th class="px-3 py-2 font-medium">Audited</th>
						<th class="px-3 py-2"></th>
					</tr>
				</thead>
				<tbody class="divide-y divide-border">
					{#each rows as row (row.id)}
						<tr class="align-top transition-colors hover:bg-muted/30">
							<td class="px-3 py-2.5"><input type="checkbox" class="size-4 accent-primary" checked={selected.has(String(row.id))} onchange={() => toggle(String(row.id))} aria-label="Select article" /></td>
							<td class="max-w-64 px-3 py-2.5">
								<p class="truncate font-medium">{row.title || row.slug || row.id}</p>
								{#if row.wordpressUrl}
									<a href={row.wordpressUrl} target="_blank" rel="noopener" dir="ltr" class="block truncate text-xs text-muted-foreground hover:text-primary">{row.wordpressUrl}</a>
								{/if}
							</td>
							<td class="px-3 py-2.5 text-end tabular-nums">{row.inlineLinks ?? 0}</td>
							<td class="px-3 py-2.5 text-end tabular-nums">{row.relatedLinks ?? 0}</td>
							<td class="px-3 py-2.5 text-end tabular-nums">
								{#if row.deadLinks}<Badge variant="secondary" class="bg-destructive/10 text-destructive">{row.deadLinks}</Badge>{:else}0{/if}
							</td>
							<td class="px-3 py-2.5 text-end tabular-nums">
								{#if row.issueCount}<Badge variant="secondary" class="bg-warning/15 text-warning">{row.issueCount}</Badge>{:else}0{/if}
							</td>
							<td class="px-3 py-2.5">
								{#if row.fixStatus}
									<StatusBadge status={row.fixStatus} />
									{#if row.needsReview}<Badge variant="secondary" class="ms-1">review</Badge>{/if}
								{:else}
									<span class="text-xs text-muted-foreground">—</span>
								{/if}
							</td>
							<td class="whitespace-nowrap px-3 py-2.5 text-xs text-muted-foreground">{row.linkAuditedAt ? locDt(row.linkAuditedAt) : "—"}</td>
							<td class="px-3 py-2.5 text-end">
								<div class="flex justify-end gap-1">
									{#if row.latestFix}
										<Button variant="ghost" size="sm" onclick={() => loadFix(String(row.latestFix.id))}>
											{fixDetail[row.latestFix.id]?.open ? "Hide" : "Details"}
										</Button>
									{/if}
									<Button variant="ghost" size="sm" onclick={() => audit({ article_ids: String(row.id) })} disabled={busy === "audit"}>Re-audit</Button>
								</div>
								{#if row.latestFix && fixDetail[row.latestFix.id]?.open}
									<div class="mt-2 text-left">
										{#if fixDetail[row.latestFix.id].loading}
											<div class="h-16 animate-pulse-soft rounded bg-muted"></div>
										{:else if fixDetail[row.latestFix.id].ctx}
											{@const d = fixDetail[row.latestFix.id].ctx!}
											<div class="rounded-[10px] border border-border bg-muted/40 p-3">
												<div class="mb-2 flex flex-wrap items-center gap-2">
													<StatusBadge status={d.fix?.status} />
													<span class="text-xs text-muted-foreground">{listOf(d.operations).length} operation(s)</span>
												</div>
												{#if listOf(d.diffs).length}
													{#each listOf<Record<string, any>>(d.diffs) as diff, i (i)}
														<div class="mb-2 rounded-[8px] border border-border bg-card p-2">
															<p class="mono-label text-[0.65rem] text-muted-foreground">Paragraph {Number(diff.paragraphIndex) + 1}</p>
															<p class="mt-1 text-xs text-muted-foreground">{diff.before}</p>
															{#if diff.after && diff.after !== diff.before}<p class="mt-1 text-xs">{diff.after}</p>{/if}
														</div>
													{/each}
												{/if}
												{#if ["applied", "unverified", "verified"].includes(String(d.fix?.status))}
													<Button variant="ghost" size="sm" class="text-warning hover:text-warning" onclick={() => rollback(String(d.fix?.id))}>Roll back</Button>
												{/if}
											</div>
										{/if}
									</div>
								{/if}
							</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	{:else}
		<div class="p-4">
			<Empty title="No published articles to audit yet." hint="Links are audited after an article is published on WordPress." />
		</div>
	{/if}
</section>
