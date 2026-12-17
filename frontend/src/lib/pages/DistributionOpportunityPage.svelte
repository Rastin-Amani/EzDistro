<script lang="ts">
	import { onDestroy } from "svelte";
	import {
		ArrowLeft,
		Copy,
		Check,
		Download,
		ExternalLink,
		RefreshCw,
		ChevronDown,
		LoaderCircle,
	} from "@lucide/svelte";
	import { Button } from "$lib/components/ui/button";
	import { Badge } from "$lib/components/ui/badge";
	import { Input } from "$lib/components/ui/input";
	import { Textarea } from "$lib/components/ui/textarea";
	import StatusBadge from "$lib/components/app/StatusBadge.svelte";
	import Empty from "$lib/components/app/Empty.svelte";
	import { runAction, getPage, isErrorEnvelope } from "$lib/api";
	import { router, navigate } from "$lib/router.svelte";
	import { onRefresh, setShellContext, startLoading, stopLoading } from "$lib/store.svelte";
	import { confirmDialog } from "$lib/confirm.svelte";
	import { listOf, locDate, locDt, statusLabel, statusTone } from "$lib/format";
	import { toast } from "svelte-sonner";

	let {
		projectId,
		campaignId,
		opportunityId,
	}: { projectId: string; campaignId: string; opportunityId: string } = $props();

	let ctx = $state<Record<string, any> | null>(null);
	let loadError = $state("");
	let busy = $state("");
	let copied = $state(false);
	let dependency = $state("");
	let seq = 0;

	const baseUrl = $derived(
		`/projects/${projectId}/distribution/${campaignId}/opportunities/${opportunityId}`,
	);

	async function load(showSpinner = true) {
		const mySeq = ++seq;
		if (showSpinner) startLoading();
		try {
			const env = await getPage(baseUrl);
			if (mySeq !== seq) return;
			if (env.kind === "template") {
				ctx = env.context ?? {};
				setShellContext(ctx);
				loadError = "";
			} else if (env.kind === "error") {
				loadError = env.message || "Something went wrong loading this writing package.";
			} else if (env.kind === "not_found") {
				loadError = "Opportunity not found or access denied.";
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

	let project = $derived<Record<string, any>>(ctx?.project ?? { id: projectId });
	let campaign = $derived<Record<string, any>>(ctx?.campaign ?? {});
	let o = $derived<Record<string, any>>(ctx?.opportunity ?? {});
	let links = $derived(listOf<Record<string, any>>(ctx?.links));
	let connections = $derived(listOf<Record<string, any>>(ctx?.connection_options));
	let evidence = $derived(listOf<Record<string, any>>(o.evidence));
	let claims = $derived(listOf<Record<string, any>>(o.claims));
	let history = $derived(listOf<Record<string, any>>(o.draftHistory));
	let benefitLabels = $derived<Record<string, string>>(ctx?.benefit_labels ?? {});
	let dependencies = $derived(listOf<string>(ctx?.dependencies));
	let canAuto = $derived(Boolean(ctx?.can_auto));
	let renderedDraft = $derived(String(ctx?.rendered_draft ?? ""));
	let sourcePublished = $derived(Boolean(ctx?.source_published));

	$effect(() => {
		dependency = String(o.dependency || "");
	});

	let headline = $derived(String(o.draftHeadline || o.headline || o.destinationName || o.platform || ""));
	let hasDraft = $derived(Boolean(o.draftBody));

	async function run(kind: string, url: string, payload: Record<string, unknown> = {}) {
		if (busy) return null;
		busy = kind;
		const env = await runAction(url, payload);
		busy = "";
		return env;
	}

	async function saveDraft(e: SubmitEvent) {
		e.preventDefault();
		const fd = new FormData(e.currentTarget as HTMLFormElement);
		await run("save", `${baseUrl}/save`, {
			headline: String(fd.get("headline") ?? ""),
			body: String(fd.get("body") ?? ""),
		});
	}

	async function generate(regenerate = false) {
		if (regenerate) {
			const ok = await confirmDialog({
				title: "Regenerate from the source?",
				description: "The current version is kept in history.",
				confirmLabel: "Regenerate",
			});
			if (!ok) return;
		}
		await run("generate", `${baseUrl}/generate`, regenerate ? { regenerate: "1" } : {});
	}

	async function markReady() {
		await run("ready", `${baseUrl}/ready`, {});
	}

	async function dismiss() {
		const ok = await confirmDialog({
			title: "Dismiss this opportunity?",
			description: "Future runs will not suggest it again for this source.",
			confirmLabel: "Dismiss",
			destructive: true,
		});
		if (!ok) return;
		await run("dismiss", `${baseUrl}/dismiss`, { reason: "" });
	}

	async function updateDependency(value: string) {
		dependency = value;
		await run("dependency", `${baseUrl}/dependency`, { dependency: value });
	}

	async function setDue(e: SubmitEvent) {
		e.preventDefault();
		const fd = new FormData(e.currentTarget as HTMLFormElement);
		await run("due", `${baseUrl}/due`, { due_date: String(fd.get("due_date") ?? "") });
	}

	async function recordPublication(e: SubmitEvent) {
		e.preventDefault();
		const fd = new FormData(e.currentTarget as HTMLFormElement);
		const url = String(fd.get("url") ?? "").trim();
		if (!url) {
			toast.error("Add the URL where you published it.");
			return;
		}
		await run("publish", `${baseUrl}/publish`, {
			url,
			published_at: String(fd.get("published_at") ?? ""),
			notes: String(fd.get("notes") ?? ""),
		});
	}

	async function publishAutomatic(e: SubmitEvent) {
		e.preventDefault();
		const fd = new FormData(e.currentTarget as HTMLFormElement);
		await run(
			"auto",
			`/projects/${projectId}/parasite/${campaignId}/opportunities/${opportunityId}/publish`,
			{ account_id: String(fd.get("account_id") ?? "") },
		);
	}

	async function schedulePiece(e: SubmitEvent) {
		e.preventDefault();
		const fd = new FormData(e.currentTarget as HTMLFormElement);
		await run(
			"schedule",
			`/projects/${projectId}/parasite/${campaignId}/opportunities/${opportunityId}/schedule`,
			{
				when: String(fd.get("when") ?? ""),
				account_id: String(fd.get("account_id") ?? ""),
			},
		);
	}

	async function confirmUncertain(published: boolean) {
		const urlInput = document.getElementById("uncertain-url") as HTMLInputElement | null;
		await run(
			"uncertain",
			`/projects/${projectId}/parasite/${campaignId}/opportunities/${opportunityId}/uncertain`,
			{ url: urlInput?.value ?? "", published: published ? "1" : "" },
		);
	}

	async function copyText() {
		try {
			await navigator.clipboard.writeText(renderedDraft);
			copied = true;
			window.setTimeout(() => (copied = false), 1600);
		} catch {
			toast.error("Could not copy to clipboard.");
		}
	}

	const toneClass: Record<string, string> = {
		error: "bg-destructive/10 text-destructive",
		warning: "bg-warning/15 text-warning",
		info: "bg-info/10 text-info",
		success: "bg-success/12 text-success",
		neutral: "bg-secondary text-secondary-foreground",
	};

	function fitTone(fit: string) {
		return statusTone(fit);
	}
</script>

{#if loadError && !ctx}
	<div class="rounded-xl border border-destructive/25 bg-destructive/5 p-5 text-sm">
		<p class="font-semibold">{loadError}</p>
		<Button variant="outline" size="sm" class="mt-3" onclick={() => void load()}>Try again</Button>
	</div>
{:else if !ctx}
	<div class="animate-pulse-soft space-y-4" aria-busy="true">
		<div class="h-24 rounded-xl bg-muted"></div>
		<div class="h-96 rounded-xl border border-border bg-card"></div>
	</div>
{:else}
	<div class="w-full space-y-4">
		<header class="mb-6 flex flex-wrap items-end justify-between gap-x-6 gap-y-4 motion-safe:animate-rise">
			<div class="min-w-0">
				<a
					class="inline-flex items-center gap-1 text-xs font-medium text-muted-foreground hover:text-primary"
					href={`/projects/${projectId}/distribution/${campaignId}`}
				>
					<ArrowLeft class="size-3.5" />
					{campaign.title}
				</a>
				<div class="mt-1.5 flex flex-wrap items-center gap-3">
					<h1 class="max-w-3xl text-[clamp(1.5rem,1.15rem+1.2vw,2.2rem)] font-extrabold leading-[1.06] tracking-[-0.035em] text-foreground">
						{headline}
					</h1>
					<StatusBadge status={o.status} tone={statusTone(o.status)} />
					<Badge variant="secondary" class={toneClass[fitTone(o.fit)] ?? ""}>
						{statusLabel(o.fit)}
					</Badge>
				</div>
				<p class="mt-2 text-sm text-muted-foreground">
					{o.platform}{#if o.destinationName && o.destinationName !== o.platform} · {o.destinationName}{/if}{#if o.format} · {o.format}{/if}
				</p>
			</div>
			<div class="flex flex-wrap items-center gap-2">
				<Button variant="ghost" size="sm" onclick={() => void load(true)}>
					<RefreshCw class="size-4" />
					Refresh
				</Button>
				{#if o.destinationUrl}
					<Button variant="ghost" size="sm" href={o.destinationUrl}>
						Open destination
					</Button>
				{/if}
				{#if hasDraft}
					<Button variant="ghost" size="sm" href={`${baseUrl}/export`} data-native>
						<Download class="size-4" />
						Export Markdown
					</Button>
				{/if}
			</div>
		</header>

		{#if o.sourceStale}
			<div class="rounded-[10px] border border-warning/30 bg-warning/5 px-4 py-3 text-sm text-warning">
				The source article changed after this draft was written. Re-read it before publishing, then regenerate or edit the draft.
			</div>
		{/if}
		{#if o.provisional}
			<div class="rounded-[10px] border border-warning/30 bg-warning/5 px-4 py-3 text-sm text-warning">
				Provisional recommendation: no live research source confirmed this destination or its current rules. Verify the community, the discussion and its link policy before posting.
			</div>
		{/if}

		<div class="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_22rem] lg:items-start">
			<div class="flex min-w-0 flex-col gap-4">
				<section class="surface min-w-0">
					<div class="flex flex-wrap items-center justify-between gap-2 border-b border-border px-5 py-3.5">
						<h2 class="mono-label text-muted-foreground">Contribution</h2>
						<div class="flex items-center gap-1.5">
							{#if o.draftVersion}
								<Badge variant="secondary" class="text-[0.65rem] tabular-nums">
									v{o.draftVersion}{o.draftEdited ? " · edited" : ""}
								</Badge>
							{/if}
							{#if hasDraft}
								<Button variant="ghost" size="xs" onclick={copyText}>
									{#if copied}<Check class="size-3.5 text-success" />{:else}<Copy class="size-3.5" />{/if}
									{copied ? "Copied" : "Copy text"}
								</Button>
							{/if}
						</div>
					</div>

					{#if hasDraft}
						<form class="flex flex-col gap-3 p-5" onsubmit={saveDraft}>
							<label class="flex min-w-0 flex-col gap-1.5">
								<span class="mono-label text-muted-foreground">Headline</span>
								<Input name="headline" class="h-9" value={o.draftHeadline || ""} maxlength={500} />
							</label>
							<label class="flex min-w-0 flex-col gap-1.5">
								<span class="mono-label text-muted-foreground">Text to publish</span>
								<Textarea
									name="body"
									class="min-h-72 font-mono text-xs leading-relaxed"
									rows={18}
									value={o.draftBody}
								></Textarea>
							</label>
							<p class="text-xs leading-relaxed text-muted-foreground">
								<b>[[LINK]]</b> marks where the link belongs. It is replaced with the live URL (or just the anchor text while the source is unpublished) in the preview, the copy button and the export.
							</p>
							<div class="flex flex-wrap items-center justify-between gap-2">
								<span class="text-xs text-muted-foreground">Generated {locDt(o.draftGeneratedAt)}</span>
								<div class="flex flex-wrap items-center gap-2">
									<Button size="sm" type="submit" disabled={busy === "save"}>
										{#if busy === "save"}<LoaderCircle class="size-4 animate-spin" />{/if}
										Save draft
									</Button>
									<Button
										size="sm"
										variant="ghost"
										onclick={() => void generate(true)}
										disabled={busy === "generate"}
									>
										{#if busy === "generate"}<LoaderCircle class="size-4 animate-spin" />{/if}
										Regenerate
									</Button>
								</div>
							</div>
						</form>
					{:else}
						<div class="p-5">
							<Empty
								title="No draft yet"
								hint="Generate a contribution written for this destination, then edit it before publishing by hand."
							>
								<Button size="sm" onclick={() => void generate(false)} disabled={busy === "generate"}>
									{#if busy === "generate"}<LoaderCircle class="size-4 animate-spin" />{/if}
									Generate the draft
								</Button>
							</Empty>
						</div>
					{/if}
				</section>

				{#if hasDraft}
					<section class="surface min-w-0">
						<div class="border-b border-border px-5 py-3.5">
							<h2 class="mono-label text-muted-foreground">Preview (what you paste)</h2>
						</div>
						<div class="p-5">
							<pre class="max-h-[32rem] overflow-auto whitespace-pre-wrap text-sm leading-relaxed" dir="auto">{renderedDraft}</pre>
						</div>
					</section>
				{/if}

				{#if history.length}
					<details class="surface group min-w-0">
						<summary class="flex cursor-pointer select-none items-center gap-2 px-5 py-3.5">
							<h2 class="mono-label text-muted-foreground">Earlier versions ({history.length})</h2>
							<ChevronDown class="ms-auto size-4 shrink-0 text-muted-foreground transition-transform group-open:rotate-180" />
						</summary>
						<ul class="divide-y divide-border border-t border-border">
							{#each [...history].reverse() as h (h.version + ":" + h.savedAt)}
								<li class="px-5 py-3">
									<p class="text-xs font-medium">
										v{h.version}{h.edited ? " · edited" : ""}
										<span class="text-muted-foreground">· {locDt(h.savedAt)}</span>
									</p>
									<p class="mt-1 text-xs text-muted-foreground">{h.headline || "(no headline)"}</p>
									<details class="mt-1">
										<summary class="cursor-pointer text-xs text-primary">Show text</summary>
										<pre class="mt-2 max-h-64 overflow-auto whitespace-pre-wrap text-xs leading-relaxed">{h.body}</pre>
									</details>
								</li>
							{/each}
						</ul>
					</details>
				{/if}
			</div>

			<aside class="flex min-w-0 flex-col gap-4">
				<section class="surface min-w-0">
					<div class="border-b border-border px-5 py-3.5">
						<h2 class="mono-label text-muted-foreground">Why this destination</h2>
					</div>
					<div class="flex flex-col gap-3 p-5 text-sm">
						{#if o.audience}
							<div>
								<p class="mono-label text-muted-foreground">Audience</p>
								<p class="mt-0.5 leading-relaxed">{o.audience}</p>
							</div>
						{/if}
						{#if o.opening}
							<div>
								<p class="mono-label text-muted-foreground">Opening</p>
								<p class="mt-0.5 whitespace-pre-wrap leading-relaxed">{o.opening}</p>
							</div>
						{/if}
						{#if o.brief}
							<div>
								<p class="mono-label text-muted-foreground">Brief</p>
								<p class="mt-0.5 whitespace-pre-wrap leading-relaxed">{o.brief}</p>
							</div>
						{/if}
						{#if o.outline}
							<div>
								<p class="mono-label text-muted-foreground">Outline</p>
								<ol class="mt-0.5 list-decimal space-y-0.5 ps-4 leading-relaxed">
									{#each listOf(o.outline) as point, i (i)}
										<li>{typeof point === "string" ? point : JSON.stringify(point)}</li>
									{/each}
								</ol>
							</div>
						{/if}
						{#if o.benefit}
							<div>
								<p class="mono-label text-muted-foreground">Expected benefit</p>
								<p class="mt-0.5 leading-relaxed">{benefitLabels[o.benefit] ?? o.benefit}</p>
							</div>
						{/if}
						{#if o.whyFit}
							<div>
								<p class="mono-label text-muted-foreground">Fit</p>
								<p class="mt-0.5 leading-relaxed">{o.whyFit}</p>
							</div>
						{/if}
						{#if o.requirements}
							<div>
								<p class="mono-label text-muted-foreground">Requirements</p>
								<p class="mt-0.5 leading-relaxed">{o.requirements}</p>
							</div>
						{/if}
						{#if o.linkPolicy}
							<div>
								<p class="mono-label text-muted-foreground">Link policy</p>
								<p class="mt-0.5 leading-relaxed">{o.linkPolicy}</p>
							</div>
						{/if}
						{#if o.nextAction}
							<div>
								<p class="mono-label text-muted-foreground">Next step</p>
								<p class="mt-0.5 leading-relaxed">{o.nextAction}</p>
							</div>
						{/if}
						<div>
							<p class="mono-label text-muted-foreground">Link plan</p>
							{#if links.length}
								<ul class="mt-1 flex flex-col gap-2">
									{#each links as l, i (i)}
										<li class={`text-xs leading-relaxed ${!l.include ? "opacity-50" : ""}`}>
											<Badge variant="secondary" class="text-[0.65rem]">{l.kind || "supporting"}</Badge>
											<b>{l.anchor || "anchor"}</b>
											{#if l.url}
												<a class="mt-0.5 block break-all text-primary hover:underline" href={l.url} target="_blank" rel="noopener">{l.url}</a>
											{:else}
												<span class="mt-0.5 block text-warning">URL pending — this link is removed before publishing.</span>
											{/if}
											{#if l.placement}<span class="mt-0.5 block text-muted-foreground">Placed: {l.placement}</span>{/if}
											{#if l.reason}<span class="mt-0.5 block text-muted-foreground">{l.reason}</span>{/if}
											{#if l.fallback}<span class="mt-0.5 block text-muted-foreground">If not allowed: {l.fallback}</span>{/if}
										</li>
									{/each}
								</ul>
							{:else if o.link && !o.link.include}
								<p class="mt-0.5 leading-relaxed">No link. Publish the contribution on its own.</p>
							{:else if o.link}
								<p class="mt-0.5 leading-relaxed">Anchor: <b>{o.link.anchor || "the full guide"}</b></p>
								{#if o.link.url}
									<a class="mt-1 inline-flex break-all text-xs text-primary hover:underline" href={o.link.url} target="_blank" rel="noopener">{o.link.url}</a>
								{:else}
									<p class="mt-1 text-xs text-warning">URL pending — the source is not published yet.</p>
								{/if}
							{:else}
								<p class="mt-0.5 leading-relaxed">No link planned.</p>
							{/if}
						</div>
					</div>
				</section>

				<section class="surface min-w-0">
					<div class="border-b border-border px-5 py-3.5">
						<h2 class="mono-label text-muted-foreground">Workflow</h2>
					</div>
					<div class="flex flex-col gap-3 p-5">
						<div class="flex flex-wrap items-center gap-2">
							{#if !["ready", "published", "scheduled", "publishing"].includes(o.status)}
								<Button size="sm" onclick={() => void markReady()} disabled={busy === "ready"}>
									{#if busy === "ready"}<LoaderCircle class="size-4 animate-spin" />{/if}
									Mark ready to publish
								</Button>
							{/if}
							{#if hasDraft}
								<Button size="sm" variant="ghost" href={`${baseUrl}/export`} data-native>
									<Download class="size-4" />
									Download
								</Button>
							{/if}
						</div>

						{#if hasDraft}
							<form class="flex flex-col gap-2 border-t border-border pt-3" onsubmit={publishAutomatic}>
								<p class="mono-label text-muted-foreground">Automatic publishing</p>
								<select
									name="account_id"
									class="h-9 w-full rounded-[10px] border border-input bg-card px-3 text-sm outline-none focus-visible:border-ring"
									aria-label="Publishing account"
								>
									<option value="">Choose an account…</option>
									{#each connections as conn (conn.id)}
										<option value={conn.id} selected={o.account === conn.id}>
											{conn.name} ({conn.platform}){conn.health !== "unknown" ? ` — ${conn.health}` : ""}
										</option>
									{/each}
								</select>
								<p class="text-xs text-muted-foreground">
									{#if canAuto}
										This format can publish automatically through the selected account.
									{:else}
										No connected account can publish this format automatically. Use the manual record below.
									{/if}
								</p>
								<div class="flex flex-wrap gap-2">
									<Button size="sm" type="submit" disabled={!canAuto || busy === "auto"}>
										{#if busy === "auto"}<LoaderCircle class="size-4 animate-spin" />{/if}
										Publish now
									</Button>
								</div>
							</form>

							<form class="flex flex-col gap-2 border-t border-border pt-3" onsubmit={schedulePiece}>
								<p class="mono-label text-muted-foreground">Schedule</p>
								<Input
									name="when"
									type="datetime-local"
									class="h-9"
									value={o.scheduledAt ? String(o.scheduledAt).slice(0, 16) : ""}
									aria-label="Publish at"
								/>
								<select
									name="account_id"
									class="h-9 w-full rounded-[10px] border border-input bg-card px-3 text-sm outline-none focus-visible:border-ring"
									aria-label="Account for the schedule"
								>
									<option value="">Choose an account…</option>
									{#each connections as conn (conn.id)}
										<option value={conn.id} selected={o.account === conn.id}>{conn.name} ({conn.platform})</option>
									{/each}
								</select>
								<Button size="sm" variant="ghost" type="submit" disabled={busy === "schedule"}>
									Schedule piece
								</Button>
							</form>
						{/if}

						{#if o.publishState === "uncertain"}
							<div class="flex flex-col gap-2 border-t border-warning/40 pt-3">
								<p class="mono-label text-warning">Uncertain result</p>
								<p class="text-xs leading-relaxed text-muted-foreground">
									The platform may have accepted this post. Check the account, then record the live URL or mark it safe to retry — never both.
								</p>
								<Input id="uncertain-url" type="url" class="h-9" placeholder="https://the-live-post…" />
								<Button
									size="sm"
									onclick={() => void confirmUncertain(true)}
									disabled={busy === "uncertain"}
								>Record as published</Button>
								<Button
									size="sm"
									variant="ghost"
									onclick={() => void confirmUncertain(false)}
									disabled={busy === "uncertain"}
								>Safe to retry</Button>
							</div>
						{/if}

						<label class="flex flex-col gap-1.5">
							<span class="mono-label text-muted-foreground">Waiting on</span>
							<select
								class="h-9 w-full rounded-[10px] border border-input bg-card px-3 text-sm outline-none focus-visible:border-ring"
								value={dependency}
								onchange={(e) => void updateDependency((e.currentTarget as HTMLSelectElement).value)}
							>
								{#each dependencies as d (d)}
									<option value={d} selected={dependency === d}>{statusLabel(d)}</option>
								{/each}
							</select>
						</label>

						<form class="flex items-end gap-2" onsubmit={setDue}>
							<label class="flex min-w-0 flex-1 flex-col gap-1.5">
								<span class="mono-label text-muted-foreground">Due date</span>
								<Input
									type="date"
									name="due_date"
									class="h-9"
									value={o.dueDate ? String(o.dueDate).slice(0, 10) : ""}
								/>
							</label>
							<Button size="sm" variant="ghost" type="submit" disabled={busy === "due"}>Set</Button>
						</form>

						<form class="flex flex-col gap-2 border-t border-border pt-3" onsubmit={recordPublication}>
							<p class="mono-label text-muted-foreground">Record publication</p>
							<Input
								type="url"
								name="url"
								class="h-9"
								placeholder="https://where-you-published.it/…"
								required
							/>
							<div class="grid grid-cols-2 gap-2">
								<Input type="date" name="published_at" class="h-9" aria-label="Publication date" />
								<Input type="text" name="notes" class="h-9" placeholder="Notes (optional)" aria-label="Publication notes" />
							</div>
							<Button size="sm" type="submit" disabled={busy === "publish"}>
								{#if busy === "publish"}<LoaderCircle class="size-4 animate-spin" />{/if}
								I published it
							</Button>
						</form>

						{#if o.status !== "dismissed"}
							<div class="border-t border-border pt-3">
								<Button
									size="sm"
									variant="ghost"
									class="text-destructive"
									onclick={() => void dismiss()}
									disabled={busy === "dismiss"}
								>Dismiss</Button>
							</div>
						{/if}
					</div>
				</section>

				{#if evidence.length}
					<section class="surface min-w-0">
						<div class="border-b border-border px-5 py-3.5">
							<h2 class="mono-label text-muted-foreground">Evidence</h2>
						</div>
						<ul class="divide-y divide-border">
							{#each evidence as e, i (i)}
								<li class="px-5 py-2.5 text-xs">
									{#if e.url}
										<a class="font-medium text-primary hover:underline" href={e.url} target="_blank" rel="noopener">{e.title || e.source}</a>
									{:else}
										<span class="font-medium">{e.title || e.source}</span>
									{/if}
									{#if e.note}<p class="mt-0.5 leading-relaxed text-muted-foreground">{e.note}</p>{/if}
									{#if e.checkedAt}<p class="mt-0.5 text-muted-foreground">Checked {locDate(e.checkedAt)}</p>{/if}
								</li>
							{/each}
						</ul>
					</section>
				{/if}

				{#if claims.length}
					<section class="surface min-w-0">
						<div class="border-b border-border px-5 py-3.5">
							<h2 class="mono-label text-muted-foreground">Check before publishing</h2>
						</div>
						<ul class="divide-y divide-border">
							{#each claims as claim, i (i)}
								<li class="px-5 py-2.5 text-xs">
									<p class="leading-relaxed">{claim.claim}</p>
									{#if claim.needs}<p class="mt-0.5 text-muted-foreground">Needs: {claim.needs}</p>{/if}
								</li>
							{/each}
						</ul>
					</section>
				{/if}

				{#if o.instructions}
					<details class="surface group min-w-0">
						<summary class="flex cursor-pointer select-none items-center gap-2 px-5 py-3.5">
							<h2 class="mono-label text-muted-foreground">Publishing instructions</h2>
							<ChevronDown class="ms-auto size-4 shrink-0 text-muted-foreground transition-transform group-open:rotate-180" />
						</summary>
						<div class="border-t border-border p-5">
							<pre class="whitespace-pre-wrap text-xs leading-relaxed">{o.instructions}</pre>
						</div>
					</details>
				{/if}

				{#if o.publishedUrl}
					<section class="surface min-w-0 border-success/40 bg-success/5">
						<div class="p-5 text-sm">
							<p class="font-semibold text-success">Published</p>
							<a
								class="mt-1 inline-flex break-all text-xs text-primary hover:underline"
								href={o.publishedUrl}
								target="_blank"
								rel="noopener"
							>{o.publishedUrl}</a>
							{#if o.publishedAt}<p class="mt-1 text-xs text-muted-foreground">{locDt(o.publishedAt)}</p>{/if}
							{#if o.publicationNotes}<p class="mt-1 text-xs text-muted-foreground">{o.publicationNotes}</p>{/if}
						</div>
					</section>
				{/if}
			</aside>
		</div>
	</div>
{/if}
