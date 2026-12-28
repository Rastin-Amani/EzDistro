<script lang="ts">
	import { onDestroy } from "svelte";
	import { ArrowLeft, Ellipsis, Check, TriangleAlert, CornerUpLeft } from "@lucide/svelte";
	import { Button } from "$lib/components/ui/button";
	import { Badge } from "$lib/components/ui/badge";
	import { Textarea } from "$lib/components/ui/textarea";
	import * as DropdownMenu from "$lib/components/ui/dropdown-menu";
	import Modal from "$lib/components/app/Modal.svelte";
	import StatusBadge from "$lib/components/app/StatusBadge.svelte";
	import Empty from "$lib/components/app/Empty.svelte";
	import { act, getPage, runAction, isErrorEnvelope } from "$lib/api";
	import { router, navigate } from "$lib/router.svelte";
	import { onRefresh, setShellContext, startLoading, stopLoading } from "$lib/store.svelte";
	import { confirmDialog } from "$lib/confirm.svelte";
	import { listOf, toInt, locDt, statusLabel } from "$lib/format";

	let { projectId, articleId }: { projectId: string; articleId: string } = $props();

	let ctx = $state<Record<string, any> | null>(null);
	let loadError = $state("");
	let seq = 0;

	const baseUrl = $derived(
		`/projects/${encodeURIComponent(projectId)}/articles/${encodeURIComponent(articleId)}`,
	);

	async function load(showSpinner = true) {
		const mySeq = ++seq;
		if (showSpinner) startLoading();
		try {
			const env = await getPage(`${baseUrl}/review`);
			if (mySeq !== seq) return;
			if (env.kind === "template") {
				ctx = env.context ?? {};
				setShellContext(ctx);
				loadError = "";
			} else if (env.kind === "error") {
				loadError = env.message || "Could not load the review page.";
			} else if (env.kind === "not_found") {
				ctx = { project: { id: projectId } };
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

	let project = $derived<Record<string, any>>(ctx?.project ?? { id: projectId, name: "" });
	let article = $derived<Record<string, any> | null>(ctx?.article ?? null);
	let sections = $derived(listOf<Record<string, any>>(ctx?.sections));
	let topic = $derived<Record<string, any> | null>(ctx?.topic ?? null);
	let revisions = $derived(listOf<Record<string, any>>(ctx?.revisions));
	let internalLinks = $derived(listOf<Record<string, any>>(ctx?.internal_links));
	let report = $derived<Record<string, any>>(ctx?.report ?? { ok: false, issues: [], stats: {} });
	let reportIssues = $derived(listOf<Record<string, any>>(report.issues));
	let qa = $derived<Record<string, any>>(ctx?.qa ?? {});
	let qaIssues = $derived(listOf<Record<string, any>>(qa.issues));
	let research = $derived<Record<string, any>>(ctx?.research ?? {});

	let qaRan = $derived(Boolean(qa.ran));
	let qaReady = $derived(Boolean(qa.ready));
	let blockers = $derived(
		reportIssues.length + (qaRan && !qaReady ? qaIssues.length : 0),
	);
	let ready = $derived(Boolean(report.ok) && (!qaRan || qaReady));
	let validationFailed = $derived(reportIssues.length > 0);
	let qaFailed = $derived(qaRan && !qaReady);
	let status = $derived(String(article?.status || ""));
	let decided = $derived(["approved", "published", "publishing"].includes(status));

	let sendBackOpen = $state(false);
	let sendBackNote = $state("");
	let sendBackError = $state("");
	let sending = $state(false);

	async function approve() {
		if (sending || !report.ok) return;
		sending = true;
		await act(`${baseUrl}/approve`, {});
		sending = false;
		await load(false);
	}

	async function publish() {
		if (sending) return;
		const ok = await confirmDialog({
			title: "Send the article to WordPress?",
			confirmLabel: "Publish to WordPress",
		});
		if (!ok) return;
		sending = true;
		await act(`${baseUrl}/publish`, {});
		sending = false;
	}

	async function openSendBack() {
		sendBackNote = "";
		sendBackError = "";
		sendBackOpen = true;
	}

	async function submitSendBack(e: SubmitEvent) {
		e.preventDefault();
		if (sending) return;
		sending = true;
		sendBackError = "";
		const env = await runAction(`${baseUrl}/send-back`, { note: sendBackNote });
		sending = false;
		if (isErrorEnvelope(env)) {
			sendBackError =
				env.kind === "error" ? env.message || "Could not return the article." : "Could not return the article.";
			return;
		}
		sendBackOpen = false;
		await load(false);
	}

	async function regenerate() {
		const ok = await confirmDialog({
			title: "Regenerate the article?",
			description: "The current version is saved to history; continue full regeneration?",
			confirmLabel: "Regenerate",
			destructive: true,
		});
		if (!ok) return;
		await act(`${baseUrl}/regenerate`, {});
	}

	async function rollback(revisionId: string) {
		const ok = await confirmDialog({
			title: "Restore this version?",
			description: "The current version is saved to history.",
			confirmLabel: "Restore",
			destructive: true,
		});
		if (!ok) return;
		await act(`${baseUrl}/revisions/${revisionId}/rollback`, {});
	}

	let outlineSections = $derived(
		listOf<Record<string, any>>(
			article?.outline && typeof article.outline === "object" ? article.outline.sections : [],
		),
	);
	let searchIntent = $derived<Record<string, any> | string>(
		research?.search_intent && typeof research.search_intent === "object"
			? research.search_intent
			: String(research?.search_intent || ""),
	);
	let intentPrimary = $derived(
		typeof searchIntent === "object" ? String(searchIntent.primary || "") : "",
	);
	let intentReaderJob = $derived(
		typeof searchIntent === "object" ? String(searchIntent.reader_job || "") : "",
	);
	let intentPlain = $derived(
		typeof searchIntent === "string" ? searchIntent : "",
	);
</script>

{#if loadError && !ctx}
	<div class="rounded-xl border border-destructive/25 bg-destructive/5 p-5 text-sm">
		<p class="font-semibold">{loadError}</p>
		<Button variant="outline" size="sm" class="mt-3" onclick={() => void load()}>Try again</Button>
	</div>
{:else if !ctx}
	<div class="animate-pulse-soft grid gap-4 lg:grid-cols-[minmax(0,1fr)_22rem]" aria-busy="true">
		<div class="space-y-4">
			<div class="h-28 rounded-xl border border-border bg-card"></div>
			<div class="h-96 rounded-xl border border-border bg-card"></div>
		</div>
		<div class="h-96 rounded-xl border border-border bg-card"></div>
	</div>
{:else if !article}
	<section class="surface p-5">
		<div class="flex flex-col items-center gap-3 py-10 text-center">
			<Empty icon={false} title="Article not found." />
			<Button size="sm" href={`/projects/${project.id}?tab=articles`}>Back to articles</Button>
		</div>
	</section>
{:else}
	<header class="mb-5 flex flex-col gap-3 motion-safe:animate-rise">
		<nav class="flex min-w-0 items-center gap-1.5 text-xs text-muted-foreground" aria-label="Breadcrumb">
			<a href={`/projects/${project.id}?tab=articles`} class="rounded-sm underline-offset-4 hover:text-foreground hover:underline">{project.name || "Articles"}</a>
			<span aria-hidden="true">/</span>
			<a href={`${baseUrl}/workspace`} class="rounded-sm underline-offset-4 hover:text-foreground hover:underline">Workspace</a>
			<span aria-hidden="true">/</span>
			<span class="text-foreground">Review</span>
		</nav>
		<div class="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
		<div class="min-w-0 max-w-3xl">
			<h1 class="text-balance text-2xl font-semibold leading-tight tracking-[-0.028em]">{article.title}</h1>
			<div class="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1.5 text-xs text-muted-foreground">
				<StatusBadge status={article.status} />
				<span class="tabular-nums">{toInt(article.wordCount)} words</span>
				{#if article.seoScore !== null && article.seoScore !== undefined}
					<span class="tabular-nums" title="SEO score">SEO {toInt(article.seoScore)}/100</span>
				{/if}
				<span class="tabular-nums" title="Revision">v{toInt(article.lastGeneratedRevision || article.outlineVersion)}</span>
				{#if article.wordpressUrl}
					<a href={article.wordpressUrl} target="_blank" rel="noopener" class="font-medium text-primary underline-offset-4 hover:underline" dir="ltr">WordPress</a>
				{/if}
			</div>
		</div>

		<div class="flex flex-wrap items-center gap-2">
			{#if status === "review" || status === "approved"}
				<Button variant="ghost" size="sm" class="text-warning hover:text-warning" onclick={() => void openSendBack()}>
					<CornerUpLeft class="size-4" />
					Return for changes
				</Button>
			{/if}
			{#if status === "review"}
				<Button size="sm" disabled={!report.ok || sending} title={!report.ok ? "Fix the failing checks before approving" : undefined} onclick={() => void approve()}>
					Approve
				</Button>
			{:else if status === "approved"}
				<Button size="sm" disabled={sending} onclick={() => void publish()}>Publish to WordPress</Button>
			{/if}
			<DropdownMenu.Root>
				<DropdownMenu.Trigger>
					{#snippet child({ props })}
						<button {...props} type="button" class="inline-flex size-9 items-center justify-center rounded-lg text-foreground transition-colors hover:bg-muted" aria-label="More actions">
							<Ellipsis class="size-4" />
						</button>
					{/snippet}
				</DropdownMenu.Trigger>
				<DropdownMenu.Content align="end" class="w-64">
					<DropdownMenu.Item onSelect={() => navigate(`${baseUrl}/workspace`)}>
						Open writing workspace
					</DropdownMenu.Item>
					<DropdownMenu.Item onSelect={() => navigate(baseUrl)}>
						Edit sections and meta
					</DropdownMenu.Item>
					{#if ["review", "approved", "sent_back", "failed"].includes(status)}
						<DropdownMenu.Separator />
						<DropdownMenu.Item onSelect={() => void regenerate()} class="text-warning focus:text-warning">
							Regenerate the article
						</DropdownMenu.Item>
					{/if}
				</DropdownMenu.Content>
			</DropdownMenu.Root>
		</div>
		</div>
	</header>

	<!-- The answer, before the evidence -->
	<section class={`surface mb-4 overflow-hidden ${ready || decided ? "border-success/40" : "border-destructive/40"}`}>
		<div class="flex items-start gap-3 border-b border-border px-5 py-4">
			<span class={`mt-0.5 grid size-8 flex-none place-items-center rounded-lg ${ready || decided ? "bg-success/10 text-success" : "bg-destructive/10 text-destructive"}`}>
				{#if ready || decided}
					<Check class="size-4" />
				{:else}
					<TriangleAlert class="size-4" />
				{/if}
			</span>
			<div class="min-w-0">
				{#if decided}
					<p class="font-semibold leading-snug">Approved — publishing is enabled</p>
					<p class="mt-1 text-xs leading-relaxed text-muted-foreground">
						This article passed review. Return it for changes if something still needs to change.
					</p>
				{:else if ready && status === "review"}
					<p class="font-semibold leading-snug">Ready to approve</p>
					<p class="mt-1 text-xs leading-relaxed text-muted-foreground">
						Every check passed. Approve to enable publishing, or return it with a note.
					</p>
				{:else if !ready}
					<p class="font-semibold leading-snug">
						{#if validationFailed && qaFailed}
							{reportIssues.length} validation {reportIssues.length === 1 ? "issue" : "issues"} and {qaIssues.length} Editorial QA {qaIssues.length === 1 ? "finding" : "findings"} to resolve
						{:else if validationFailed}
							{reportIssues.length} validation {reportIssues.length === 1 ? "issue" : "issues"} to resolve
						{:else}
							{qaIssues.length} Editorial QA {qaIssues.length === 1 ? "finding" : "findings"} to resolve
						{/if}
					</p>
					<p class="mt-1 text-xs leading-relaxed text-muted-foreground">
						{#if status === "review"}
							{#if qaFailed}Clear the Editorial QA findings{#if validationFailed}, fix the failing checks{/if}, then approve.{:else}Fix the failing checks, then approve.{/if}
						{:else if status === "draft"}
							This draft is not in review yet. Fix the findings in the workspace, then submit it for review.
						{:else}
							Fix the findings in the workspace, then return the article to review.
						{/if}
					</p>
				{:else if ready}
					<p class="font-semibold leading-snug">Checks passed — not in review yet</p>
					<p class="mt-1 text-xs leading-relaxed text-muted-foreground">
						{status === "draft" ? "Submit this draft for review from the workspace to approve and publish it." : "New findings will be checked when the article returns to review."}
					</p>
				{/if}
			</div>
		</div>
		<div class="grid grid-cols-2 gap-3 p-5 sm:grid-cols-4">
			<div class="min-w-0">
				<p class="mono-label text-muted-foreground">Words</p>
				<p class="mt-1 text-2xl font-extrabold tabular-nums tracking-[-0.03em]">{toInt(report.stats?.words)}</p>
				<p class="mt-0.5 text-xs text-muted-foreground">minimum {toInt(report.stats?.min_words)}</p>
			</div>
			<div class="min-w-0">
				<p class="mono-label text-muted-foreground">Sections</p>
				<p class="mt-1 text-2xl font-extrabold tabular-nums tracking-[-0.03em]">{toInt(report.stats?.sections)}</p>
			</div>
			<div class="min-w-0">
				<p class="mono-label text-muted-foreground">Validation</p>
				<p class={`mt-1 text-2xl font-extrabold tabular-nums tracking-[-0.03em] ${report.ok ? "text-success" : "text-destructive"}`}>
					{toInt(reportIssues.length)}
				</p>
				<p class="mt-0.5 text-xs text-muted-foreground">{report.ok ? "all checks passed" : "blocking issues"}</p>
			</div>
			<div class="min-w-0">
				<p class="mono-label text-muted-foreground">Editorial QA</p>
				<p class={`mt-1 text-2xl font-extrabold tabular-nums tracking-[-0.03em] ${qaReady ? "text-success" : "text-warning"}`}>
					{qaRan ? toInt(qaIssues.length) : 0}
				</p>
				<p class="mt-0.5 text-xs text-muted-foreground">
					{qaReady ? "clean" : qaRan ? "findings" : "not audited"}
				</p>
			</div>
		</div>
	</section>

	<div class="grid grid-cols-1 items-start gap-4 lg:grid-cols-[minmax(0,1fr)_22rem]">
		<!-- Read the article first -->
		<div class="flex min-w-0 flex-col gap-4">
			<section class="surface min-w-0 overflow-hidden">
				<div class="flex flex-wrap items-center justify-between gap-2 border-b border-border px-5 py-3.5">
					<h2 class="mono-label text-muted-foreground">Article</h2>
					<div class="min-w-0 text-xs text-muted-foreground">
						<code class="font-mono" dir="ltr">/{article.slug || ""}</code>
					</div>
				</div>
				<div class="p-4 sm:p-6">
					{#if article.finalHtml}
						<article class="article-prose" dir="auto">{@html article.finalHtml}</article>
					{:else}
						<Empty compact title="No content has been generated" hint="Regenerate the article, then review it here." />
					{/if}
					{#if article.metaDescription}
						<div class="mt-5 border-t border-border pt-3">
							<p class="mono-label text-muted-foreground">Meta description</p>
							<p class="mt-1 text-sm leading-relaxed text-foreground">{article.metaDescription}</p>
						</div>
					{/if}
				</div>
			</section>

			{#if outlineSections.length}
				<details class="surface group min-w-0 overflow-hidden">
					<summary class="flex cursor-pointer select-none items-center gap-2 px-5 py-3.5 group-open:border-b group-open:border-border">
						<h2 class="mono-label text-muted-foreground">Outline</h2>
						<Badge variant="secondary" class="bg-secondary text-secondary-foreground text-xs tabular-nums">{outlineSections.length}</Badge>
					</summary>
					<ol class="flex flex-col gap-1.5 p-5">
						{#each outlineSections as plan, i (i)}
							<li class="rounded-lg border border-border px-3 py-1.5 text-sm">
								<span class="font-semibold">{i + 1}. {plan.heading}</span>
								{#if plan.content_brief}
									<p class="mt-0.5 text-xs text-muted-foreground">{plan.content_brief}</p>
								{/if}
							</li>
						{/each}
					</ol>
				</details>
			{/if}

			{#if article.generatedContent && article.generatedContent !== article.finalHtml}
				<div class="rounded-xl border border-warning/30 bg-warning/10 px-4 py-3 text-sm text-warning" role="status">
					The generated version (v{toInt(article.lastGeneratedRevision)}) differs from what is shown — restore it from history if needed.
				</div>
			{/if}
		</div>

		<!-- The evidence -->
		<aside class="order-first flex min-w-0 flex-col gap-4 lg:order-none lg:sticky lg:top-4">
			<section class={`surface min-w-0 overflow-hidden ${report.ok ? "border-success/40" : "border-destructive/40"}`}>
				<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
					<h2 class="mono-label text-muted-foreground">Checks</h2>
					{#if report.ok}
						<span class="inline-flex items-center gap-1.5 text-xs font-medium"><span class="size-1.5 rounded-full bg-success" aria-hidden="true"></span>Passed</span>
					{:else}
						<Badge variant="secondary" class="bg-destructive/10 text-destructive">
							{reportIssues.length} {reportIssues.length === 1 ? "issue" : "issues"}
						</Badge>
					{/if}
				</div>
				<div class="p-5 text-xs">
					{#if report.ok}
						<p class="text-muted-foreground">All validation checks passed.</p>
					{:else}
						<ul class="flex flex-col gap-1.5">
							{#each reportIssues as issue, i (i)}
								<li class="rounded-lg border border-destructive/20 bg-destructive/5 px-2.5 py-1.5">
									<div class="flex items-center gap-2 text-xs">
										<Badge variant="secondary" class="shrink-0 bg-destructive/10 text-destructive text-xs">
											{issue.code}
										</Badge>
										<span class="text-destructive">{issue.message}</span>
									</div>
								</li>
							{/each}
						</ul>
					{/if}
				</div>
			</section>

			<section class={`surface min-w-0 overflow-hidden ${qaReady ? "border-success/40" : qaRan ? "border-warning/40" : ""}`}>
				<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
					<h2 class="mono-label text-muted-foreground">Editorial QA</h2>
					{#if qaRan}
						<span class="inline-flex items-center gap-1.5 text-xs font-medium"><span class={`size-1.5 rounded-full ${qaReady ? "bg-success" : "bg-warning"}`} aria-hidden="true"></span>{qaReady ? "Clean" : "Needs attention"}</span>
					{:else}
						<Badge variant="secondary" class="bg-secondary text-secondary-foreground">Not audited</Badge>
					{/if}
				</div>
				<div class="flex flex-col gap-2 p-5 text-xs">
					{#if !qaRan}
						<p class="text-muted-foreground">No LLM audit ran for this article — configure the Article QA prompts to enable it.</p>
					{:else}
						{#if qa.summary}
							<p class="leading-relaxed text-foreground">{qa.summary}</p>
						{/if}
						{#if qa.repaired}
							<p class="text-success">Repaired automatically from QA findings and re-validated.</p>
						{/if}
						{#if qaIssues.length}
							<ul class="flex flex-col gap-1.5">
								{#each qaIssues as issue, i (i)}
									{@const severe = ["critical", "high"].includes(String(issue.severity))}
									<li class={`rounded-lg border px-2.5 py-1.5 ${severe ? "border-destructive/20 bg-destructive/5" : "border-warning/20 bg-warning/5"}`}>
										<div class="flex items-center gap-2 text-xs">
											{#if issue.severity}
												<Badge variant="secondary" class={`shrink-0 text-xs ${severe ? "bg-destructive/10 text-destructive" : "bg-warning/15 text-warning"}`}>
													{issue.severity}
												</Badge>
											{/if}
											<span class={severe ? "text-destructive" : "text-warning"}>{issue.problem}</span>
										</div>
										{#if issue.required_fix}
											<p class="mt-1 text-xs text-muted-foreground">Fix: {issue.required_fix}</p>
										{:else if issue.location}
											<p class="mt-1 text-xs text-muted-foreground">{issue.location}</p>
										{/if}
									</li>
								{/each}
							</ul>
						{:else}
							<p class="text-muted-foreground">No issues reported.</p>
						{/if}
					{/if}
				</div>
			</section>

			<section class="surface min-w-0 overflow-hidden">
				<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
					<h2 class="mono-label text-muted-foreground">Article details</h2>
				</div>
				<dl class="flex flex-col gap-1.5 p-5 text-xs">
					<div class="flex items-baseline justify-between gap-3">
						<dt class="shrink-0 text-muted-foreground">Revision</dt>
						<dd class="min-w-0 break-words text-end">v{toInt(article.lastGeneratedRevision) || "—"}</dd>
					</div>
					<div class="flex items-baseline justify-between gap-3">
						<dt class="shrink-0 text-muted-foreground">Generated</dt>
						<dd class="min-w-0 break-words text-end">{article.generatedAt ? locDt(article.generatedAt) : "—"}</dd>
					</div>
					<div class="flex items-baseline justify-between gap-3">
						<dt class="shrink-0 text-muted-foreground">SEO score</dt>
						<dd class="min-w-0 break-words text-end font-bold text-primary">{toInt(article.seoScore)}/100</dd>
					</div>
					{#if topic}
						<div class="flex items-baseline justify-between gap-3">
							<dt class="shrink-0 text-muted-foreground">Keyword</dt>
							<dd class="min-w-0 break-words text-end">{topic.keyword || "—"}</dd>
						</div>
					{/if}
					{#if Object.keys(research).length}
						{#if intentPrimary}
							<div class="flex items-baseline justify-between gap-3">
								<dt class="shrink-0 text-muted-foreground">Search intent</dt>
								<dd class="min-w-0 break-words text-end">{intentPrimary}</dd>
							</div>
						{/if}
						{#if intentReaderJob}
							<div class="flex items-baseline justify-between gap-3">
								<dt class="shrink-0 text-muted-foreground">Reader job</dt>
								<dd class="min-w-0 break-words text-end">{intentReaderJob}</dd>
							</div>
						{/if}
						{#if intentPlain}
							<div class="flex items-baseline justify-between gap-3">
								<dt class="shrink-0 text-muted-foreground">Search intent</dt>
								<dd class="min-w-0 break-words text-end">{intentPlain}</dd>
							</div>
						{/if}
						<div class="flex items-baseline justify-between gap-3">
							<dt class="shrink-0 text-muted-foreground">Key questions</dt>
							<dd class="min-w-0 break-words text-end">{listOf(research.essential_questions).length}</dd>
						</div>
						<div class="flex items-baseline justify-between gap-3">
							<dt class="shrink-0 text-muted-foreground">Content gaps</dt>
							<dd class="min-w-0 break-words text-end">{listOf(research.content_gaps).length}</dd>
						</div>
						<div class="flex items-baseline justify-between gap-3">
							<dt class="shrink-0 text-muted-foreground">Entities</dt>
							<dd class="min-w-0 break-words text-end">{listOf(research.entities).length}</dd>
						</div>
					{/if}
				</dl>
			</section>

			{#if internalLinks.length}
				<section class="surface min-w-0 overflow-hidden">
					<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
						<h2 class="mono-label text-muted-foreground">Internal links</h2>
						<Badge variant="secondary" class="bg-secondary text-secondary-foreground text-xs tabular-nums">{internalLinks.length}</Badge>
					</div>
					<ul class="flex flex-col gap-1.5 p-5 text-xs">
						{#each internalLinks as link, i (link.url ?? i)}
							<li class="truncate">
								<a href={link.url} target="_blank" rel="noopener" class="text-primary hover:underline" dir="ltr">{link.title}</a>
							</li>
						{/each}
					</ul>
				</section>
			{/if}

			{#if sections.length}
				<details class="surface group min-w-0 overflow-hidden">
					<summary class="flex cursor-pointer select-none items-center gap-2 px-5 py-3.5 group-open:border-b group-open:border-border">
						<h2 class="mono-label text-muted-foreground">Section provenance</h2>
					</summary>
					<ul class="flex flex-col gap-1 p-5 text-xs">
						{#each sections as s, i (s.id)}
							<li class="flex items-center justify-between gap-2 rounded-lg border border-border px-2 py-1">
								<span class="truncate text-foreground">{i + 1}. {s.heading}</span>
								<span class="flex shrink-0 items-center gap-1">
									{#if s.model}
										<span class="hidden font-mono text-foreground sm:inline" dir="ltr">{s.provider}/{s.model}</span>
									{/if}
									{#if s.promptVersion}
										<Badge variant="secondary" class="bg-info/10 text-info text-xs">v{s.promptVersion}</Badge>
									{/if}
									{#if s.generationLatency}
										<span class="tabular-nums text-muted-foreground">{toInt(s.generationLatency)}ms</span>
									{/if}
								</span>
							</li>
						{/each}
					</ul>
				</details>
			{/if}

			<details class="surface group min-w-0 overflow-hidden">
				<summary class="flex cursor-pointer select-none items-center gap-2 px-5 py-3.5 group-open:border-b group-open:border-border">
					<h2 class="mono-label text-muted-foreground">Version history</h2>
					{#if revisions.length}
						<Badge variant="secondary" class="bg-secondary text-secondary-foreground text-xs tabular-nums">{revisions.length}</Badge>
					{/if}
				</summary>
				<div class="p-5">
					{#if revisions.length}
						<ul class="flex flex-col gap-1 text-xs">
							{#each revisions as r (r.id)}
								<li class="flex items-center justify-between gap-2 rounded-lg border border-border px-2 py-1">
									<span class="flex min-w-0 items-center gap-1.5">
										<Badge variant="secondary" class="shrink-0 bg-secondary text-secondary-foreground text-xs">v{toInt(r.revision)}</Badge>
										<Badge variant="secondary" class="shrink-0 bg-info/10 text-info text-xs">{r.kind}</Badge>
										<span class="truncate text-foreground">{r.note || locDt(r.created)}</span>
									</span>
									{#if r.revision !== article.lastGeneratedRevision}
										<Button variant="ghost" size="xs" class="shrink-0" onclick={() => void rollback(String(r.id))}>Restore</Button>
									{/if}
								</li>
							{/each}
						</ul>
					{:else}
						<p class="text-xs text-muted-foreground">No history recorded.</p>
					{/if}
				</div>
			</details>
		</aside>
	</div>

	<Modal bind:open={sendBackOpen} title="Return for changes">
		<form onsubmit={submitSendBack} class="flex flex-col gap-3">
			<Textarea
				name="note"
				rows={3}
				placeholder="What needs to change? Recorded in history."
				aria-label="Reason for returning this article"
				bind:value={sendBackNote}
			/>
			{#if sendBackError}
				<p class="rounded-lg border border-destructive/25 bg-destructive/5 px-3 py-2 text-sm text-destructive" role="alert">{sendBackError}</p>
			{/if}
			<div class="flex gap-3">
				<Button type="submit" variant="secondary" class="flex-1 bg-warning/15 text-warning hover:bg-warning/20" disabled={sending}>
					{sending ? "Returning…" : "Return for changes"}
				</Button>
				<Button type="button" variant="ghost" onclick={() => (sendBackOpen = false)}>Cancel</Button>
			</div>
		</form>
	</Modal>
{/if}
