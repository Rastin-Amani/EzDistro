<script lang="ts">
	import { onDestroy } from "svelte";
	import { ArrowLeft, Ellipsis } from "@lucide/svelte";
	import { Button } from "$lib/components/ui/button";
	import { Badge } from "$lib/components/ui/badge";
	import { Input } from "$lib/components/ui/input";
	import { Textarea } from "$lib/components/ui/textarea";
	import * as DropdownMenu from "$lib/components/ui/dropdown-menu";
	import StatusBadge from "$lib/components/app/StatusBadge.svelte";
	import Empty from "$lib/components/app/Empty.svelte";
	import { act, getPage, runAction } from "$lib/api";
	import { router, navigate } from "$lib/router.svelte";
	import { onRefresh, setShellContext, startLoading, stopLoading } from "$lib/store.svelte";
	import { confirmDialog } from "$lib/confirm.svelte";
	import { listOf, toInt, locDt } from "$lib/format";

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
			const env = await getPage(baseUrl);
			if (mySeq !== seq) return;
			if (env.kind === "template") {
				ctx = env.context ?? {};
				setShellContext(ctx);
				loadError = "";
			} else if (env.kind === "error") {
				loadError = env.message || "Something went wrong loading the article.";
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
	let multilingual = $derived<Record<string, any>>(ctx?.multilingual ?? {});
	let candidates = $derived(listOf<Record<string, any>>(ctx?.translation_candidates));
	let publishRuns = $derived(listOf<Record<string, any>>(ctx?.publish_runs));
	let resumeJob = $derived<Record<string, any> | null>(ctx?.resume_job ?? null);
	let resumeLabel = $derived(String(ctx?.resume_label || ""));
	let gscLink = $derived(String(ctx?.gsc_link || ""));

	let metaTitle = $state("");
	let metaDescription = $state("");
	let wpLang = $state("");
	let translationOf = $state("");
	let busy = $state("");

	$effect(() => {
		if (!article) return;
		metaTitle = String(article.title || "");
		metaDescription = String(article.metaDescription || "");
		wpLang = String(article.wpLang || "");
		translationOf = String(article.translationOf || "");
	});

	let wordpressUrl = $derived(String(article?.wordpressUrl || ""));
	let validation = $derived<Record<string, any> | null>(article?.validation ?? null);
	let isPolylang = $derived(String(multilingual.stack || "") === "polylang");
	let canPublish = $derived(
		Boolean(
			article &&
				article.finalHtml &&
				!["published", "publishing"].includes(String(article.status)),
		),
	);

	async function resume() {
		if (busy) return;
		busy = "resume";
		await act(`${baseUrl}/resume`, {});
		busy = "";
	}

	async function publish() {
		if (busy) return;
		const ok = await confirmDialog({
			title: "Send the article to WordPress?",
			confirmLabel: "Publish",
		});
		if (!ok) return;
		busy = "publish";
		await act(`${baseUrl}/publish`, {});
		busy = "";
	}

	async function distribute() {
		await runAction(`/projects/${projectId}/distribution/start`, {
			source_type: "article",
			article_id: articleId,
		});
	}

	async function submitIndexNow() {
		if (!wordpressUrl) return;
		await act(`/projects/${projectId}/index-now/submit`, { urls: wordpressUrl });
	}

	async function regenerateArticle() {
		const ok = await confirmDialog({
			title: "Regenerate the article?",
			description: "The current version is saved to history; continue full regeneration?",
			confirmLabel: "Regenerate",
			destructive: true,
		});
		if (!ok) return;
		await act(`${baseUrl}/regenerate`, {});
	}

	async function regenerateSection(sectionId: string) {
		const ok = await confirmDialog({
			title: "Regenerate this section?",
			description: "It will be marked for regeneration.",
			confirmLabel: "Regenerate",
			destructive: true,
		});
		if (!ok) return;
		await act(`${baseUrl}/regenerate`, { section_id: sectionId });
	}

	async function saveSection(e: SubmitEvent, section: Record<string, any>) {
		e.preventDefault();
		const fd = new FormData(e.currentTarget as HTMLFormElement);
		await act(`${baseUrl}/sections/${section.id}`, {
			heading: String(fd.get("heading") ?? ""),
			content_brief: String(fd.get("content_brief") ?? ""),
			content: String(fd.get("content") ?? ""),
		});
	}

	async function saveMeta(e: SubmitEvent) {
		e.preventDefault();
		const payload: Record<string, unknown> = {
			title: metaTitle,
			meta_description: metaDescription,
		};
		if (isPolylang) {
			payload.wp_lang = wpLang;
			payload.translation_of = translationOf;
		}
		await act(`${baseUrl}/meta`, payload);
	}

	function openExternal(url: string) {
		if (url) window.open(url, "_blank", "noopener");
	}
</script>

{#if loadError && !ctx}
	<div class="rounded-xl border border-destructive/25 bg-destructive/5 p-5 text-sm">
		<p class="font-semibold">{loadError}</p>
		<Button variant="outline" size="sm" class="mt-3" onclick={() => void load()}>Try again</Button>
	</div>
{:else if !ctx}
	<div class="animate-pulse-soft grid gap-4 lg:grid-cols-[minmax(0,1fr)_22rem]" aria-busy="true">
		<div class="space-y-4">
			<div class="h-96 rounded-xl border border-border bg-card"></div>
			<div class="h-64 rounded-xl border border-border bg-card"></div>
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
	<header class="mb-5 flex flex-wrap items-start justify-between gap-x-6 gap-y-3 motion-safe:animate-rise">
		<div class="flex min-w-0 items-start gap-2.5">
			<Button
				variant="ghost"
				size="icon-sm"
				href={`/projects/${project.id}?tab=articles`}
				class="mt-0.5 flex-none"
				aria-label="Back to articles"
			>
				<ArrowLeft class="size-5 rtl:rotate-180" />
			</Button>
			<div class="min-w-0">
				{#if project.name}
					<p class="mono-label text-muted-foreground">{project.name}</p>
				{/if}
				<h1 class="mt-0.5 truncate text-lg font-extrabold tracking-[-0.02em] sm:text-xl">{article.title}</h1>
				<div class="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
					<StatusBadge status={article.status} class="h-5 px-2 text-[0.6875rem]" />
					<span class="tabular-nums">{toInt(article.wordCount)} words</span>
					{#if article.seoScore !== null && article.seoScore !== undefined}
						<Badge variant="secondary" class="bg-info/10 text-info" title="SEO score">SEO {toInt(article.seoScore)}/100</Badge>
					{/if}
					<span class="tabular-nums text-muted-foreground" title="Revision">v{toInt(article.lastGeneratedRevision || article.outlineVersion)}</span>
					{#if wordpressUrl}
						<a href={wordpressUrl} target="_blank" rel="noopener" class="text-primary hover:underline" dir="ltr">WordPress</a>
					{/if}
				</div>
			</div>
		</div>
		<div class="flex flex-wrap items-center gap-2">
			{#if article.status === "failed" && resumeJob}
				<Button
					size="sm"
					disabled={busy === "resume"}
					title="Continue from the last failed step without regenerating content"
					onclick={() => void resume()}
				>
					Resume {resumeLabel}
				</Button>
			{:else if canPublish}
				<Button size="sm" disabled={busy === "publish"} onclick={() => void publish()}>Publish</Button>
			{/if}
			<Button variant="ghost" size="sm" href={`${baseUrl}/review`}>Review</Button>
			<DropdownMenu.Root>
				<DropdownMenu.Trigger>
					{#snippet child({ props })}
						<button {...props} type="button" class="inline-flex size-8 items-center justify-center rounded-[10px] text-foreground/80 transition-colors hover:bg-muted hover:text-foreground" aria-label="More actions">
							<Ellipsis class="size-4" />
						</button>
					{/snippet}
				</DropdownMenu.Trigger>
				<DropdownMenu.Content align="end" class="w-64">
					<DropdownMenu.Item onSelect={() => navigate(`${baseUrl}/workspace`)}>
						Open writing workspace
					</DropdownMenu.Item>
					<DropdownMenu.Item onSelect={() => void distribute()}>
						Distribute this article
					</DropdownMenu.Item>
					{#if wordpressUrl}
						<DropdownMenu.Item onSelect={() => openExternal(wordpressUrl)}>
							View on WordPress
						</DropdownMenu.Item>
						<DropdownMenu.Item onSelect={() => void submitIndexNow()}>
							Tell search engines (IndexNow)
						</DropdownMenu.Item>
						{#if gscLink}
							<DropdownMenu.Item onSelect={() => openExternal(gscLink)}>
								Request indexing on Google
							</DropdownMenu.Item>
						{/if}
					{/if}
					<DropdownMenu.Separator />
					<DropdownMenu.Item onSelect={() => void regenerateArticle()} class="text-warning focus:text-warning">
						Regenerate the article
					</DropdownMenu.Item>
				</DropdownMenu.Content>
			</DropdownMenu.Root>
		</div>
	</header>

	<div class="grid grid-cols-1 items-start gap-4 lg:grid-cols-[minmax(0,1fr)_22rem]">
		<div class="flex min-w-0 flex-col gap-4">
			<section class="surface min-w-0 overflow-hidden">
				<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
					<h2 class="mono-label text-muted-foreground">Preview</h2>
					{#if article.finalHtml}
						<span class="text-xs text-muted-foreground">sanitized — what WordPress receives</span>
					{/if}
				</div>
				{#if article.finalHtml}
					<div class="p-5">
						<article class="article-prose" dir="auto">{@html article.finalHtml}</article>
					</div>
				{:else}
					<div class="p-5">
						<Empty title="No content yet" hint="This article has not been generated. Resume or regenerate it, then preview it here." />
					</div>
				{/if}
			</section>

			<section class="surface min-w-0 overflow-hidden">
				<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
					<h2 class="mono-label text-muted-foreground">Sections</h2>
					<span class="text-xs text-muted-foreground">{sections.length} in the outline</span>
				</div>
				<div class="flex flex-col gap-3 p-5">
					{#each sections as s, index (s.id)}
						<details class="overflow-hidden rounded-xl border border-border" open={s.status !== "done"}>
							<summary class="flex cursor-pointer select-none items-center gap-2 px-3 py-2 text-sm">
								<span class="text-xs tabular-nums text-muted-foreground">{index + 1}</span>
								<span class="truncate font-semibold">{s.heading}</span>
								{#if s.model}
									<span class="hidden sm:inline-flex">
										<Badge variant="secondary" class="bg-secondary text-secondary-foreground text-[0.6875rem]" dir="ltr">{s.model}</Badge>
									</span>
								{/if}
								{#if s.promptVersion}
									<Badge variant="secondary" class="bg-info/10 text-info text-[0.6875rem]" title="Prompt version">v{s.promptVersion}</Badge>
								{/if}
								<span class="ms-auto"><StatusBadge status={s.status} class="h-5 px-2 text-[0.6875rem]" /></span>
							</summary>
							<form onsubmit={(e) => void saveSection(e, s)} class="flex flex-col gap-4 border-t border-border p-3">
								<label class="flex min-w-0 flex-col gap-1">
									<span class="truncate text-xs font-medium">Section heading</span>
									<Input name="heading" value={s.heading ?? ""} />
								</label>
								<label class="flex min-w-0 flex-col gap-1">
									<span class="truncate text-xs font-medium">Content brief</span>
									<Textarea name="content_brief" rows={3} value={s.contentBrief || ""} />
								</label>
								<label class="flex min-w-0 flex-col gap-1">
									<span class="truncate text-xs font-medium">HTML content</span>
									<Textarea name="content" class="min-h-40 font-mono text-xs" dir="auto" value={s.content || ""} />
								</label>
								<div class="flex flex-wrap items-center justify-between gap-2 border-t border-border pt-3">
									<span class="text-xs text-muted-foreground">
										{#if s.generationLatency}
											Generated in {toInt(s.generationLatency)}ms — {toInt(s.generationAttempts)} attempt(s)
										{:else}
											Not generated
										{/if}
										{#if s.tokenUsage?.completion_tokens}
											· {toInt(s.tokenUsage.completion_tokens)} tokens
										{/if}
									</span>
									<div class="flex gap-2">
										<Button variant="ghost" size="sm" onclick={() => void regenerateSection(String(s.id))}>Regenerate</Button>
										<Button type="submit" size="sm">Save section</Button>
									</div>
								</div>
							</form>
						</details>
					{:else}
						<Empty compact title="No sections yet" hint="Generate the outline first." />
					{/each}
				</div>
			</section>
		</div>

		<aside class="flex min-w-0 flex-col gap-4 lg:sticky lg:top-4">
			{#if validation}
				<section class={`min-w-0 overflow-hidden rounded-xl border bg-card ${validation.ok ? "border-success/40" : "border-destructive/40"}`}>
					<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
						<h2 class="mono-label text-muted-foreground">Checks</h2>
						<Badge variant="secondary" class={validation.ok ? "bg-success/12 text-success" : "bg-destructive/10 text-destructive"}>
							{validation.ok ? "Passed" : "Failed"}
						</Badge>
					</div>
					<div class="flex flex-col gap-3 p-5 text-xs">
						{#if validation.stats}
							<p class="text-muted-foreground">
								{toInt(validation.stats.words)} words · {toInt(validation.stats.sections)} sections · minimum {toInt(validation.stats.min_words)}
							</p>
						{/if}
						{#if listOf(validation.issues).length}
							<ul class="flex flex-col gap-1.5">
								{#each listOf<Record<string, any>>(validation.issues) as issue, i (i)}
									<li class="rounded-[10px] border border-destructive/20 bg-destructive/5 px-2.5 py-1.5">
										<div class="flex items-center gap-2 text-xs">
											<Badge variant="secondary" class="shrink-0 bg-destructive/10 text-destructive text-[0.6875rem]">
												{issue.section ? `Section ${issue.section}` : issue.code}
											</Badge>
											<span class="text-destructive">{issue.message}</span>
										</div>
									</li>
								{/each}
							</ul>
						{:else}
							<p class="text-muted-foreground">No blocking problems.</p>
						{/if}
					</div>
				</section>
			{/if}

			<section class="surface min-w-0 overflow-hidden">
				<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
					<h2 class="mono-label text-muted-foreground">Title and meta</h2>
				</div>
				<form onsubmit={saveMeta} class="flex flex-col gap-4 p-5">
					<label class="flex min-w-0 flex-col gap-1">
						<span class="truncate text-xs font-medium">Title</span>
						<Input name="title" dir="auto" bind:value={metaTitle} />
					</label>
					<label class="flex min-w-0 flex-col gap-1">
						<span class="truncate text-xs font-medium">Meta description</span>
						<Textarea name="meta_description" rows={3} dir="auto" bind:value={metaDescription} />
					</label>
					{#if isPolylang}
						<label class="flex min-w-0 flex-col gap-1">
							<span class="truncate text-xs font-medium">Polylang language code</span>
							<Input name="wp_lang" dir="ltr" bind:value={wpLang} placeholder={String(multilingual.defaultLang || "en")} />
							<span class="text-xs text-muted-foreground">Polylang's code (en, fa, pt_BR), not the locale. Each locale is its own project.</span>
						</label>
						<label class="flex min-w-0 flex-col gap-1">
							<span class="truncate text-xs font-medium">Translation of</span>
							<select
								name="translation_of"
								class="h-9 w-full rounded-[10px] border border-input bg-card px-3 text-sm outline-none focus-visible:border-ring focus-visible:ring-2 focus-visible:ring-ring/30"
								bind:value={translationOf}
							>
								<option value="">Original — no source</option>
								{#each candidates as candidate (candidate.id)}
									<option value={candidate.id}>{candidate.title} ({candidate.wpLang || "?"})</option>
								{/each}
							</select>
						</label>
						{#if article.hreflangStatus && article.hreflangStatus !== "unknown"}
							<div class="flex items-center gap-2 text-xs">
								<StatusBadge status={article.hreflangStatus} class="h-5 px-2 text-[0.6875rem]" />
								<span class="text-muted-foreground">hreflang read back from the live page</span>
							</div>
						{/if}
					{/if}
					<Button type="submit" size="sm" class="self-end">Save</Button>
				</form>
			</section>

			{#if publishRuns.length}
				<details class="surface group min-w-0 overflow-hidden">
					<summary class="flex cursor-pointer select-none items-center gap-2 px-5 py-3.5 group-open:border-b group-open:border-border">
						<h2 class="mono-label text-muted-foreground">Publish history</h2>
						<Badge variant="secondary" class="bg-secondary text-secondary-foreground text-[0.6875rem] tabular-nums">{publishRuns.length}</Badge>
					</summary>
					<ul class="flex flex-col gap-2 p-5">
						{#each publishRuns as r (r.id)}
							<li class="flex items-center justify-between gap-2 text-xs">
								<span class="flex min-w-0 items-center gap-1.5">
									<span class="tabular-nums text-muted-foreground">#{toInt(r.attempt, 1)}</span>
									<StatusBadge status={r.status} class="h-5 px-2 text-[0.6875rem]" />
									{#if r.wordpressUrl}
										<a href={r.wordpressUrl} target="_blank" rel="noopener" class="truncate text-primary hover:underline" dir="ltr">Post {r.wordpressPostId || ""}</a>
									{/if}
								</span>
								<span class="shrink-0 text-muted-foreground">{locDt(r.created)}</span>
							</li>
						{/each}
					</ul>
				</details>
			{/if}
		</aside>
	</div>
{/if}
