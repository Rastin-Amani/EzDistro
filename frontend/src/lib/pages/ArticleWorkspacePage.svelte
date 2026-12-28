<script lang="ts">
	import { onDestroy } from "svelte";
	import {
		ArrowLeft,
		Ellipsis,
		LoaderCircle,
		ChevronUp,
		ChevronDown,
		X,
		Eye,
		Pencil,
	} from "@lucide/svelte";
	import { Button } from "$lib/components/ui/button";
	import { Badge } from "$lib/components/ui/badge";
	import { Input } from "$lib/components/ui/input";
	import { Textarea } from "$lib/components/ui/textarea";
	import * as DropdownMenu from "$lib/components/ui/dropdown-menu";
	import StatusBadge from "$lib/components/app/StatusBadge.svelte";
	import Empty from "$lib/components/app/Empty.svelte";
	import { act, getPage, getPartial, runAction, isErrorEnvelope } from "$lib/api";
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
			const env = await getPage(baseUrl + "/workspace");
			if (mySeq !== seq) return;
			if (env.kind === "template") {
				ctx = env.context ?? {};
				setShellContext(ctx);
				loadError = "";
			} else if (env.kind === "error") {
				loadError = env.message || "Something went wrong loading the article workspace.";
			} else if (env.kind === "not_found") {
				ctx = { project: { id: projectId } };
			}
		} finally {
			if (showSpinner) stopLoading();
		}
	}

	async function poll() {
		const env = await getPartial(baseUrl + "/workspace", true);
		if (env.kind === "template" && env.context) {
			ctx = env.context;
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
	let internalLinks = $derived(listOf<Record<string, any>>(ctx?.internal_links));
	let imageSlots = $derived(listOf<Record<string, any>>(ctx?.image_slots));
	let publishRuns = $derived(listOf<Record<string, any>>(ctx?.publish_runs));
	let resumeJob = $derived<Record<string, any> | null>(ctx?.resume_job ?? null);
	let resumeLabel = $derived(String(ctx?.resume_label || ""));
	let pbUrl = $derived(String(ctx?.pb_url || ""));

	let generatingSections = $derived(
		sections.filter((s) => ["pending", "generating"].includes(String(s.status))),
	);
	let doneCount = $derived(sections.filter((s) => s.status === "done").length);
	let allSectionsDone = $derived(
		sections.length > 0 && sections.every((s) => s.status === "done"),
	);
	let isGenerating = $derived(
		Boolean(
			article &&
				(article.status === "generating" || generatingSections.length > 0),
		),
	);

	let timer: ReturnType<typeof setInterval> | null = null;
	$effect(() => {
		const active = isGenerating;
		if (timer) {
			clearInterval(timer);
			timer = null;
		}
		if (active) timer = setInterval(() => void poll(), 4000);
	});
	onDestroy(() => {
		if (timer) clearInterval(timer);
	});

	let status = $derived(String(article?.status || ""));
	let wordpressUrl = $derived(String(article?.wordpressUrl || ""));
	let validation = $derived<Record<string, any> | null>(article?.validation ?? null);
	let validationIssues = $derived(listOf<Record<string, any>>(validation?.issues));

	let metaTitle = $state("");
	let metaDescription = $state("");
	let metaDirty = $state(false);
	$effect(() => {
		if (!article) return;
		if (metaDirty) return;
		metaTitle = String(article.title || "");
		metaDescription = String(article.metaDescription || "");
	});

	let addOpen = $state(false);
	let newHeading = $state("");
	let newBrief = $state("");

	let busy = $state("");

	/* Done sections open as readable prose; editing reveals the source form. */
	let editing = $state<Record<string, boolean>>({});
	function hasPreview(s: Record<string, any>): boolean {
		return Boolean(s.content) && s.status !== "pending" && s.status !== "generating";
	}
	function isEditing(s: Record<string, any>): boolean {
		return editing[String(s.id)] ?? !hasPreview(s);
	}
	function setEditing(s: Record<string, any>, next: boolean) {
		editing[String(s.id)] = next;
	}

	async function runPrimary(kind: string, url: string, confirmOpts?: Parameters<typeof confirmDialog>[0]) {
		if (busy) return;
		if (confirmOpts) {
			const ok = await confirmDialog(confirmOpts);
			if (!ok) return;
		}
		busy = kind;
		await act(url, {});
		busy = "";
	}

	async function distributeOrNavigate(path: string) {
		navigate(path);
	}

	async function rebuild() {
		if (busy) return;
		busy = "assemble";
		await act(`${baseUrl}/assemble`, {});
		busy = "";
	}

	async function regenerateArticle() {
		const ok = await confirmDialog({
			title: "Regenerate the whole article?",
			description: "Existing content is replaced.",
			confirmLabel: "Regenerate",
			destructive: true,
		});
		if (!ok) return;
		await act(`${baseUrl}/regenerate`, {});
	}

	async function saveMeta(e: SubmitEvent) {
		e.preventDefault();
		const env = await act(`${baseUrl}/meta`, {
			title: metaTitle,
			meta_description: metaDescription,
		});
		if (!isErrorEnvelope(env)) {
			metaDirty = false;
			await load(false);
		}
	}

	async function saveSection(e: SubmitEvent, s: Record<string, any>) {
		e.preventDefault();
		const fd = new FormData(e.currentTarget as HTMLFormElement);
		const env = await act(`${baseUrl}/sections/${s.id}`, {
			heading: String(fd.get("heading") ?? ""),
			keyword: String(fd.get("keyword") ?? ""),
			content_brief: String(fd.get("content_brief") ?? ""),
			content: String(fd.get("content") ?? ""),
		});
		if (!isErrorEnvelope(env)) setEditing(s, false);
	}

	async function regenerateSection(sectionId: string) {
		const ok = await confirmDialog({
			title: "Regenerate this section?",
			description: "It will be rewritten by the provider.",
			confirmLabel: "Regenerate",
			destructive: true,
		});
		if (!ok) return;
		await act(`${baseUrl}/regenerate`, { section_id: sectionId });
	}

	async function moveSection(index: number, direction: "up" | "down") {
		await act(`${baseUrl}/outline/sections/${index}/move`, { direction });
	}

	async function deleteSection(index: number) {
		const ok = await confirmDialog({
			title: "Delete this section?",
			description: "The section is removed from the outline.",
			confirmLabel: "Delete",
			destructive: true,
		});
		if (!ok) return;
		await act(`${baseUrl}/outline/sections/${index}/delete`, {});
	}

	async function addSection(e: SubmitEvent) {
		e.preventDefault();
		if (!newHeading.trim()) return;
		const env = await act(`${baseUrl}/outline/sections/add`, {
			heading: newHeading,
			content_brief: newBrief,
		});
		if (!isErrorEnvelope(env)) {
			newHeading = "";
			newBrief = "";
			addOpen = false;
		}
	}

	async function retryRun(runId: string) {
		await act(`${baseUrl}/publish-runs/${runId}/retry`, {});
	}

	// ── Images pane ────────────────────────────────────────────────────────
	let plan = $derived<Record<string, any> | null>(
		article?.imagePlan &&
			typeof article.imagePlan === "object" &&
			!Array.isArray(article.imagePlan)
			? article.imagePlan
			: null,
	);
	let planImages = $derived(listOf<Record<string, any>>(plan?.images));
	let interiorCount = $derived(planImages.filter((img) => img.role === "interior").length);

	function imageUrl(row: Record<string, any>): string {
		return `${pbUrl}/api/files/article_images/${row.id}/${row.optimizedFile}`;
	}

	async function queueImagePlan() {
		const ok = await confirmDialog({
			title: "Rebuild the image plan?",
			description: "The current prompts will be replaced.",
			confirmLabel: "Rebuild plan",
		});
		if (!ok) return;
		await act(`${baseUrl}/images/plan`, {});
	}

	async function generateImage(slot: Record<string, any>) {
		await act(`${baseUrl}/images/generate`, {
			role: slot.role,
			section_key: slot.key,
		});
	}

	async function regenerateImage(row: Record<string, any>) {
		const ok = await confirmDialog({
			title: "Create a new version?",
			description: "The current version is kept.",
			confirmLabel: "Regenerate",
		});
		if (!ok) return;
		await act(`${baseUrl}/images/${row.id}/regenerate`, {});
	}

	async function optimizeImage(row: Record<string, any>) {
		await act(`${baseUrl}/images/${row.id}/optimize`, {});
	}

	async function publishImage(row: Record<string, any>, cover: boolean) {
		await act(`${baseUrl}/images/${row.id}/publish`, {
			featured: cover ? "1" : "0",
		});
	}

	async function saveImageMeta(e: SubmitEvent, row: Record<string, any>) {
		e.preventDefault();
		const fd = new FormData(e.currentTarget as HTMLFormElement);
		await act(`${baseUrl}/images/${row.id}/metadata`, {
			alt_text: String(fd.get("alt_text") ?? ""),
			caption: String(fd.get("caption") ?? ""),
		});
	}

	async function selectImageVersion(row: Record<string, any>) {
		await act(`${baseUrl}/images/${row.id}/select`, {});
	}

	async function removeImageVersion(row: Record<string, any>) {
		const ok = await confirmDialog({
			title: "Deactivate this version?",
			description: "The version stays in history.",
			confirmLabel: "Delete",
			destructive: true,
		});
		if (!ok) return;
		await act(`${baseUrl}/images/${row.id}/remove`, {});
	}
</script>

{#if loadError && !ctx}
	<div class="rounded-xl border border-destructive/25 bg-destructive/5 p-5 text-sm">
		<p class="font-semibold">{loadError}</p>
		<Button variant="outline" size="sm" class="mt-3" onclick={() => void load()}>Try again</Button>
	</div>
{:else if !ctx}
	<div class="animate-pulse-soft grid gap-4 lg:grid-cols-[minmax(0,1fr)_21rem]" aria-busy="true">
		<div class="space-y-4">
			<div class="h-64 rounded-xl border border-border bg-card"></div>
			<div class="h-64 rounded-xl border border-border bg-card"></div>
		</div>
		<div class="h-64 rounded-xl border border-border bg-card"></div>
	</div>
{:else if !article}
	<section class="surface p-5">
		<div class="flex flex-col items-center gap-3 py-10 text-center">
			<Empty icon={false} title="Article not found." />
			<Button size="sm" href={`/projects/${project.id}?tab=articles`}>Back to articles</Button>
		</div>
	</section>
{:else}
	<div id="workspace-page" class="flex flex-col gap-5">
		<header class="flex flex-col gap-3 motion-safe:animate-rise">
			<nav class="flex min-w-0 items-center gap-1.5 text-xs text-muted-foreground" aria-label="Breadcrumb">
				<a href="/projects" class="rounded-sm underline-offset-4 hover:text-foreground hover:underline">Websites</a>
				<span aria-hidden="true">/</span>
				<a href={`/projects/${project.id}?tab=overview`} class="truncate rounded-sm underline-offset-4 hover:text-foreground hover:underline">{project.name}</a>
				<span aria-hidden="true">/</span>
				<a href={`/projects/${project.id}?tab=articles`} class="rounded-sm underline-offset-4 hover:text-foreground hover:underline">Articles</a>
				<span aria-hidden="true">/</span>
				<span class="text-foreground">Workspace</span>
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
						{#if wordpressUrl}
							<a href={wordpressUrl} target="_blank" rel="noopener" class="font-medium text-primary underline-offset-4 hover:underline" dir="ltr">WordPress</a>
						{/if}
					</div>
				</div>

				<div class="flex flex-wrap items-center gap-2">
					{#if status === "review"}
						<Button size="sm" href={`${baseUrl}/review`}>Review and approve</Button>
					{:else if status === "approved"}
						<Button size="sm" disabled={busy === "publish"} onclick={() => void runPrimary("publish", `${baseUrl}/publish`, { title: "Send the article to WordPress?", confirmLabel: "Publish" })}>Publish</Button>
					{:else if status === "published"}
						<Button size="sm" disabled={busy === "update"} onclick={() => void runPrimary("update", `${baseUrl}/update`, { title: "Update the WordPress post with the current version?", confirmLabel: "Update" })}>Update</Button>
					{:else if (status === "sent_back" || status === "failed") && resumeJob}
						<Button
							size="sm"
							disabled={busy === "resume"}
							title="Continue from the last failed step without regenerating content"
							onclick={() => void runPrimary("resume", `${baseUrl}/resume`)}
						>Resume {resumeLabel}</Button>
					{/if}
					{#if status === "approved" || status === "sent_back"}
						<Button variant="ghost" size="sm" href={`${baseUrl}/review`}>Review</Button>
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
							<DropdownMenu.Item onSelect={() => navigate(baseUrl)}>Article detail</DropdownMenu.Item>
							{#if wordpressUrl}
								<DropdownMenu.Item onSelect={() => window.open(wordpressUrl, "_blank", "noopener")}>View on WordPress</DropdownMenu.Item>
							{/if}
							{#if article.finalHtml && !["published", "publishing"].includes(status) && (status !== "generating" || allSectionsDone)}
								<DropdownMenu.Item onSelect={() => void rebuild()} title="Rebuild the article from the current sections">Rebuild from sections</DropdownMenu.Item>
							{/if}
							{#if status !== "published"}
								<DropdownMenu.Item onSelect={() => void regenerateArticle()} class="text-warning focus:text-warning">Regenerate the article</DropdownMenu.Item>
							{:else}
								<DropdownMenu.Item onSelect={() => void runPrimary("unpublish", `${baseUrl}/unpublish`, { title: "Make the WordPress post private (unpublish)?", confirmLabel: "Unpublish", destructive: true })} class="text-warning focus:text-warning">Unpublish</DropdownMenu.Item>
							{/if}
						</DropdownMenu.Content>
					</DropdownMenu.Root>
				</div>
			</div>
		</header>

		{#if status === "generating"}
			<div class="flex items-start gap-3 rounded-lg border border-info/30 bg-info/10 px-4 py-3" role="status">
				<LoaderCircle class="mt-0.5 size-4 shrink-0 animate-spin text-info" />
				<div class="min-w-0">
					<strong class="block text-sm">
						{#if !sections.length}
							Preparing outline and sections…
						{:else if generatingSections.length}
							Writing sections — {doneCount} of {sections.length} ready
						{:else}
							Sections ready — building the final article
						{/if}
					</strong>
					<span class="mt-0.5 block text-xs text-muted-foreground">
						This page refreshes itself until the article moves to Review. If a section fails, regenerate that section.
					</span>
				</div>
			</div>
		{/if}

		<div class="grid grid-cols-1 items-start gap-5 lg:grid-cols-[minmax(0,1fr)_19rem] xl:grid-cols-[12.5rem_minmax(0,1fr)_19rem]">
			<!-- Writing desk -->
			<div class="order-1 flex min-w-0 flex-col gap-6 lg:col-start-1 lg:row-start-1 xl:col-start-2">
				{#if !sections.length}
					<Empty title="No sections yet" hint="Generate the outline first." />
				{:else}
					<section aria-labelledby="article-sections-title">
						<div class="mb-2 flex items-baseline justify-between gap-3">
							<h2 id="article-sections-title" class="text-sm font-semibold tracking-[-0.01em]">Sections</h2>
							<span class="text-xs tabular-nums text-muted-foreground">{doneCount} of {sections.length} written</span>
						</div>

						<div class="surface divide-y divide-border overflow-hidden">
							{#each sections as s, index (s.id)}
								{@const sectionGenerating = ["pending", "generating"].includes(String(s.status))}
								{@const preview = hasPreview(s) && !isEditing(s)}
								<article id={`section-${s.id}`} class="min-w-0 scroll-mt-20 px-5 py-5 sm:px-6 sm:py-6">
									<header class="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
										<div class="flex min-w-0 items-baseline gap-2.5">
											<h3 class="min-w-0 text-balance text-lg font-semibold leading-snug tracking-[-0.02em]">{s.heading}</h3>
										</div>
										<div class="flex flex-none flex-wrap items-center gap-2">
											{@render sectionBadge(s)}
										</div>
									</header>

									{#if s.keyword}
										<p class="mt-1 text-xs text-muted-foreground">Focus: {s.keyword}</p>
									{/if}

									{#if sectionGenerating}
										<div class="mt-4 flex flex-wrap items-center gap-x-2 gap-y-1 rounded-lg border border-warning/25 bg-warning/5 px-3 py-2 text-xs">
											<span class="text-muted-foreground">Writing this section — saving is disabled until it finishes.</span>
										</div>
									{/if}

									{#if preview}
										<div class="article-prose mt-4" dir="auto">{@html s.content}</div>
										<div class="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-border pt-3">
											<span class="flex min-w-0 items-center gap-2 text-xs text-muted-foreground">
												{#if s.generationLatency}
													Written in {toInt(s.generationLatency)}ms
												{/if}
												{#if s.model}
													<span class="truncate font-mono" dir="ltr">{s.provider}/{s.model}</span>
												{/if}
											</span>
											<div class="flex flex-wrap gap-1.5">
												<Button variant="ghost" size="sm" onclick={() => void regenerateSection(String(s.id))}>
													<LoaderCircle class={`size-3.5 ${busy === `section-${s.id}` ? "animate-spin" : ""}`} />
													Regenerate
												</Button>
												<Button variant="outline" size="sm" onclick={() => setEditing(s, true)}>
													<Pencil class="size-3.5" />
													Edit section
												</Button>
											</div>
										</div>
									{:else}
										<form onsubmit={(e) => void saveSection(e, s)} class="mt-4 flex flex-col gap-3.5">
											<div class="grid gap-3 sm:grid-cols-2">
												<label class="flex min-w-0 flex-col gap-1">
													<span class="text-xs font-medium text-muted-foreground">Section heading</span>
													<Input id={`section-heading-${s.id}`} name="heading" value={s.heading ?? ""} />
												</label>
												<label class="flex min-w-0 flex-col gap-1">
													<span class="text-xs font-medium text-muted-foreground">Keyword</span>
													<Input id={`section-keyword-${s.id}`} name="keyword" value={s.keyword ?? ""} />
												</label>
											</div>

											<label class="flex min-w-0 flex-col gap-1">
												<span class="text-xs font-medium text-muted-foreground">Content brief</span>
												<Textarea id={`section-brief-${s.id}`} name="content_brief" rows={2} value={s.contentBrief || ""} />
											</label>

											<label class="flex min-w-0 flex-col gap-1">
												<span class="text-xs font-medium text-muted-foreground">Section HTML</span>
												<Textarea
													id={`section-content-${s.id}`}
													name="content"
													class="min-h-52 font-mono text-xs leading-relaxed"
													dir="auto"
													disabled={sectionGenerating}
													value={s.content || ""}
												/>
											</label>

											<div class="flex flex-wrap items-center justify-between gap-2 border-t border-border pt-3">
												<span class="flex min-w-0 items-center gap-2 text-xs text-muted-foreground">
													{#if s.generationLatency}
														Written in {toInt(s.generationLatency)}ms
													{/if}
													{#if s.model}
														<span class="truncate font-mono" dir="ltr">{s.provider}/{s.model}</span>
													{/if}
												</span>
												<div class="flex flex-wrap gap-1.5">
													<Button variant="ghost" size="sm" onclick={() => void regenerateSection(String(s.id))} disabled={sectionGenerating}>
														Regenerate
													</Button>
													{#if hasPreview(s)}
														<Button type="button" variant="ghost" size="sm" onclick={() => setEditing(s, false)}>
															<Eye class="size-3.5" />
															Preview
														</Button>
													{/if}
													<Button type="submit" size="sm" disabled={sectionGenerating}>Save section</Button>
												</div>
											</div>
										</form>
									{/if}
								</article>
							{/each}
						</div>
					</section>
				{/if}

				<!-- Images -->
				<section class="min-w-0" id="images-pane" aria-labelledby="article-images-title">
					<div class="mb-2 flex flex-wrap items-center justify-between gap-2">
						<div class="flex items-center gap-2">
							<h2 id="article-images-title" class="text-sm font-semibold tracking-[-0.01em]">Article images</h2>
							{#if plan}
								<span class="text-xs tabular-nums text-muted-foreground">Plan v{toInt(article.imagePlanVersion, 1)}</span>
							{/if}
						</div>
						<Button variant="outline" size="sm" class="bg-card" onclick={() => void queueImagePlan()}>Image plan</Button>
					</div>

					<div class="surface flex flex-col gap-4 p-5">
						{#if !plan}
							<div class="flex flex-col gap-1 py-2">
								<p class="text-sm font-semibold">The image plan has not been created</p>
								<p class="text-sm text-muted-foreground">Build the image plan first to generate the cover and in-text images.</p>
							</div>
						{:else}
							<p class="text-xs leading-relaxed text-muted-foreground">
								{planImages.length} images in the plan: 1 cover + {interiorCount} in-text images. Each regeneration creates a new version; successful versions are never overwritten.
							</p>
						{/if}

						{#each imageSlots as slot (slot.key)}
							{@const row = slot.active as Record<string, any> | null | undefined}
							{@const spec = slot.spec as Record<string, any> | null | undefined}
							{@const isCover = slot.role === "cover"}
							{@const versions = listOf<Record<string, any>>(slot.versions)}
							<div class="flex flex-col gap-3 border-t border-border pt-4 first:border-t-0 first:pt-0" data-image-slot={slot.key}>
								<div class="flex flex-wrap items-center justify-between gap-2">
									<div class="flex min-w-0 items-center gap-2">
										<Badge variant="secondary" class={isCover ? "bg-primary/10 text-primary" : "bg-secondary text-secondary-foreground"}>
											{isCover ? "Article cover" : "In-text image"}
										</Badge>
										{#if row}
											<StatusBadge status={row.status} />
										{/if}
										{#if spec?.purpose}
											<span class="truncate text-xs text-muted-foreground">{spec.purpose}</span>
										{/if}
									</div>
									{#if row?.estimatedCost}
										<span class="whitespace-nowrap text-xs tabular-nums" title="Estimated generation cost">${Number(row.estimatedCost).toFixed(3)}</span>
									{:else if row && row.status === "ready"}
										<span class="whitespace-nowrap text-xs text-muted-foreground">Cost: unknown</span>
									{/if}
								</div>

								{#if row && row.status === "ready" && row.optimizedFile}
									<figure class="flex flex-col gap-1.5">
										<img
											src={imageUrl(row)}
											alt={row.altText || spec?.alt_text || ""}
											width={row.width || undefined}
											height={row.height || undefined}
											class="w-full max-h-80 rounded-lg border border-border object-cover"
											loading={isCover ? undefined : "lazy"}
											decoding="async"
										/>
										{#if row.caption}
											<figcaption class="text-xs text-muted-foreground">{row.caption}</figcaption>
										{/if}
									</figure>
								{:else if row && row.status === "failed" && row.error}
									<div class="rounded-lg border border-destructive/25 bg-destructive/5 p-2.5 text-xs leading-relaxed text-destructive">
										<span class="font-semibold">Error ({row.error.category || "unknown"}):</span>
										{row.error.message || "—"}
										{#if row.error.retryable}
											<span class="text-muted-foreground">— Retryable</span>
										{/if}
									</div>
								{/if}

								{#if spec}
									<div class="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
										{#if spec.aspect_ratio}
											<span>Aspect ratio: {spec.aspect_ratio}</span>
										{/if}
										{#if spec.suggested_size}
											<span>Dimensions: {spec.suggested_size[0]}×{spec.suggested_size[1]}</span>
										{/if}
										{#if spec.semantic_role}
											<span>Semantic role: {spec.semantic_role}</span>
										{/if}
									</div>
									<details class="rounded-lg border border-border bg-muted/30 px-3 py-2">
										<summary class="cursor-pointer select-none text-xs font-medium text-muted-foreground">Image prompt</summary>
										<div class="mt-2 flex flex-col gap-1.5 text-xs leading-relaxed text-foreground">
											<p dir="auto" class="whitespace-pre-wrap">{spec.prompt}</p>
											{#if spec.alt_text}
												<p><span class="font-semibold">Alt text:</span> {spec.alt_text}</p>
											{/if}
											{#if spec.caption}
												<p><span class="font-semibold">Description:</span> {spec.caption}</p>
											{/if}
										</div>
									</details>
								{/if}

								<div class="flex flex-wrap items-center gap-1.5">
									{#if !row || row.status === "failed"}
										<Button size="sm" onclick={() => void generateImage(slot)}>Image generation</Button>
									{:else if row.status === "ready"}
										<Button variant="outline" size="sm" class="bg-card" onclick={() => void regenerateImage(row)}>Regenerate</Button>
										<Button variant="ghost" size="sm" title="Re-optimize with the current settings (format/dimensions)" onclick={() => void optimizeImage(row)}>Re-optimize</Button>
										<Button variant="ghost" size="sm" title="Upload to WordPress (existing media is reused on repeats)" onclick={() => void publishImage(row, isCover)}>Upload to WordPress</Button>
									{:else}
										<LoaderCircle class="size-4 animate-spin text-muted-foreground" aria-hidden="true" />
										<span class="text-xs text-muted-foreground">Processing…</span>
									{/if}

									{#if row?.wordpressMediaId}
										<Badge variant="secondary" class="bg-secondary text-secondary-foreground" title={row.wordpressUrl}>WP #{row.wordpressMediaId}</Badge>
									{/if}
								</div>

								{#if row && row.status === "ready"}
									<form onsubmit={(e) => void saveImageMeta(e, row)} class="grid items-end gap-2 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto]">
										<label class="flex min-w-0 flex-col gap-1">
											<span class="text-xs font-medium text-muted-foreground">Alt text</span>
											<Input
												name="alt_text"
												dir="auto"
												maxlength={300}
												value={row.altText || spec?.alt_text || ""}
												placeholder="A natural image description for search engines"
											/>
										</label>
										<label class="flex min-w-0 flex-col gap-1">
											<span class="text-xs font-medium text-muted-foreground">Caption — optional</span>
											<Input name="caption" dir="auto" maxlength={300} value={row.caption || spec?.caption || ""} />
										</label>
										<Button type="submit" variant="outline" size="sm" class="bg-card">Save info</Button>
									</form>
								{/if}

								{#if versions.length > 1}
									<details class="rounded-lg border border-border px-3 py-2">
										<summary class="cursor-pointer select-none text-xs font-medium text-muted-foreground">Versions ({versions.length})</summary>
										<div class="mt-2 flex flex-col gap-2">
											{#each versions as v (v.id)}
												<div class="flex flex-wrap items-center justify-between gap-2 text-xs" data-image-version={v.id}>
													<div class="flex min-w-0 items-center gap-2">
														<span class="font-semibold tabular-nums">v{toInt(v.version)}</span>
														<StatusBadge status={v.status} />
														{#if v.provider}
															<span class="truncate text-muted-foreground">{v.provider}/{v.model}</span>
														{/if}
														{#if v.optimizedFile}
															<img src={imageUrl(v)} alt="" class="h-8 w-14 rounded object-cover" loading="lazy" />
														{/if}
													</div>
													<div class="flex items-center gap-1">
														{#if v.status === "ready" && !v.active}
															<Button variant="ghost" size="xs" onclick={() => void selectImageVersion(v)}>Use this image</Button>
														{/if}
														{#if v.active}
															<Badge variant="secondary" class="bg-success/12 text-success">Active</Badge>
														{/if}
														<Button variant="ghost" size="xs" class="text-destructive hover:text-destructive" onclick={() => void removeImageVersion(v)}>Delete</Button>
													</div>
												</div>
											{/each}
										</div>
									</details>
								{/if}
							</div>
						{/each}
					</div>
				</section>
			</div>

			<!-- Outline -->
			<aside class="order-3 min-w-0 lg:order-2 lg:col-span-2 lg:col-start-1 lg:row-start-2 xl:sticky xl:top-16 xl:col-span-1 xl:col-start-1 xl:row-start-1" aria-label="Outline">
				<div class="surface min-w-0 overflow-hidden">
					<div class="flex items-center justify-between gap-2 border-b border-border px-4 py-3">
						<h2 class="mono-label text-muted-foreground">Outline</h2>
						<span class="text-xs tabular-nums text-muted-foreground">{sections.length} {sections.length === 1 ? "section" : "sections"}</span>
					</div>
					<div class="flex flex-col p-2">
						{#each sections as s, index (s.id)}
							<div class={`group relative flex items-start gap-2 rounded-lg px-2 py-2 transition-colors ${s.status === "generating" ? "bg-primary/5" : "hover:bg-muted/50"}`}>
								<span class={`mt-1.5 size-1.5 flex-none rounded-full ${s.status === "generating" || s.status === "pending" ? "bg-warning" : s.status === "failed" ? "bg-destructive" : "bg-success"}`} aria-hidden="true"></span>
								<div class="min-w-0 flex-1">
									<a href={`#section-${s.id}`} class="block truncate rounded-sm text-xs font-medium underline-offset-4 hover:underline" title={s.heading}>
										{s.heading}
									</a>
									<span class="sr-only">{s.status}</span>
								</div>
								<div class="absolute end-1 top-1/2 flex -translate-y-1/2 items-center rounded-md bg-muted px-0.5 transition-opacity group-focus-within:pointer-events-auto group-focus-within:opacity-100 group-hover:pointer-events-auto group-hover:opacity-100 [@media(hover:hover)]:pointer-events-none [@media(hover:hover)]:opacity-0">
									<button
										type="button"
										class="grid size-6 place-items-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-30"
										disabled={index === 0}
										title="Move up"
										aria-label={`Move ${s.heading} up`}
										onclick={() => void moveSection(index, "up")}
									>
										<ChevronUp class="size-3.5" />
									</button>
									<button
										type="button"
										class="grid size-6 place-items-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-30"
										disabled={index === sections.length - 1}
										title="Move down"
										aria-label={`Move ${s.heading} down`}
										onclick={() => void moveSection(index, "down")}
									>
										<ChevronDown class="size-3.5" />
									</button>
									<button
										type="button"
										class="grid size-6 place-items-center rounded-md text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
										title="Delete"
										aria-label={`Delete ${s.heading}`}
										onclick={() => void deleteSection(index)}
									>
										<X class="size-3.5" />
									</button>
								</div>
							</div>
						{:else}
							<p class="px-2 py-3 text-xs text-muted-foreground">No sections yet.</p>
						{/each}

						<details class="mt-1 rounded-lg border border-dashed border-border px-3 py-2" bind:open={addOpen}>
							<summary class="cursor-pointer select-none text-xs font-medium text-muted-foreground">Add section</summary>
							<form onsubmit={addSection} class="mt-2.5 flex flex-col gap-2">
								<Input name="heading" class="h-8 text-xs" placeholder="Section heading" aria-label="New section heading" required bind:value={newHeading} />
								<Textarea name="content_brief" class="min-h-16 text-xs" rows={2} placeholder="Content brief" aria-label="New section content brief" bind:value={newBrief} />
								<Button type="submit" size="xs">Add section</Button>
							</form>
						</details>
					</div>
				</div>
			</aside>

			<!-- Context rail -->
			<aside class="surface order-2 min-w-0 self-start lg:order-3 overflow-hidden lg:col-start-2 lg:row-start-1 xl:sticky xl:top-16 xl:col-start-3" aria-label="Article details">
				<section aria-labelledby="article-meta-heading">
					<div class="border-b border-border px-4 py-3">
						<h2 id="article-meta-heading" class="mono-label text-muted-foreground">Title and meta</h2>
					</div>
					<form onsubmit={saveMeta} class="flex flex-col gap-3.5 p-4">
						<label class="flex min-w-0 flex-col gap-1">
							<span class="text-xs font-medium text-muted-foreground">Title</span>
							<Input
								id="article-meta-title"
								name="title"
								dir="auto"
								bind:value={metaTitle}
								oninput={() => (metaDirty = true)}
							/>
						</label>
						<label class="flex min-w-0 flex-col gap-1">
							<span class="text-xs font-medium text-muted-foreground">Meta description</span>
							<Textarea
								id="article-meta-description"
								name="meta_description"
								rows={3}
								dir="auto"
								bind:value={metaDescription}
								oninput={() => (metaDirty = true)}
							/>
						</label>
						<Button type="submit" size="sm" class="self-end">Save meta</Button>
					</form>
				</section>

				<section class={`border-t border-border ${validation && !validation.ok ? "bg-destructive/[0.03]" : ""}`} aria-labelledby="article-checks-title">
					<div class="flex items-center justify-between gap-2 border-b border-border px-4 py-3">
						<h2 id="article-checks-title" class="mono-label text-muted-foreground">Checks</h2>
						{#if validation}
							{#if validation.ok}
								<span class="inline-flex items-center gap-1.5 text-xs font-medium text-foreground"><span class="size-1.5 rounded-full bg-success" aria-hidden="true"></span>Passed</span>
							{:else}
								<span class="inline-flex items-center gap-1.5 text-xs font-medium text-destructive"><span class="size-1.5 rounded-full bg-destructive" aria-hidden="true"></span>{validationIssues.length} {validationIssues.length === 1 ? "issue" : "issues"}</span>
							{/if}
						{/if}
					</div>
					<div class="p-4 text-xs">
						{#if !validation}
							<p class="text-muted-foreground">Not validated yet — checks run when the article is reviewed.</p>
						{:else if validation.ok}
							<p class="text-muted-foreground">All checks passed.</p>
						{:else}
							<ul class="flex flex-col gap-2">
								{#each validationIssues as issue, i (i)}
									<li class="border-s-2 border-destructive ps-2.5">
										<span class="block font-medium text-destructive">{issue.section ? `Section ${issue.section}` : issue.code}</span>
										<span class="mt-0.5 block leading-relaxed text-muted-foreground">{issue.message}</span>
									</li>
								{/each}
							</ul>
						{/if}
						{#if validation?.stats}
							<p class="mt-3 border-t border-border pt-3 text-muted-foreground">
								{toInt(validation.stats.words)} words · {toInt(validation.stats.sections)} sections · minimum {toInt(validation.stats.min_words)}
							</p>
						{/if}
					</div>
				</section>

				<section class="border-t border-border" aria-labelledby="article-details-title">
					<div class="border-b border-border px-4 py-3">
						<h2 id="article-details-title" class="mono-label text-muted-foreground">Article</h2>
					</div>
					<dl class="flex flex-col gap-2 p-4 text-xs">
						<div class="flex items-baseline justify-between gap-3">
							<dt class="shrink-0 text-muted-foreground">SEO score</dt>
							<dd class="min-w-0 break-words text-end font-semibold tabular-nums text-foreground">{toInt(article.seoScore)}/100</dd>
						</div>
						<div class="flex items-baseline justify-between gap-3">
							<dt class="shrink-0 text-muted-foreground">Outline version</dt>
							<dd class="min-w-0 break-words text-end tabular-nums">v{toInt(article.outlineVersion)}</dd>
						</div>
						{#if topic}
							<div class="flex items-baseline justify-between gap-3">
								<dt class="shrink-0 text-muted-foreground">Keyword</dt>
								<dd class="min-w-0 break-words text-end">{topic.keyword || "—"}</dd>
							</div>
							<div class="flex items-baseline justify-between gap-3">
								<dt class="shrink-0 text-muted-foreground">Topic</dt>
								<dd class="min-w-0 break-words text-end">{topic.title || "—"}</dd>
							</div>
						{/if}
					</dl>
				</section>

				<section class="border-t border-border" aria-labelledby="article-links-title">
					<div class="border-b border-border px-4 py-3">
						<h2 id="article-links-title" class="mono-label text-muted-foreground">Internal links</h2>
					</div>
					<div class="p-4 text-xs">
						{#if internalLinks.length}
							<ul class="flex flex-col gap-1.5">
								{#each internalLinks as link, i (link.url ?? i)}
									<li class="truncate">
										<a href={link.url} target="_blank" rel="noopener" class="text-primary underline-offset-4 hover:underline" dir="ltr">{link.title}</a>
									</li>
								{/each}
							</ul>
						{:else}
							<p class="text-muted-foreground">No internal links yet. Review the article to collect them.</p>
						{/if}
					</div>
				</section>

				{#if publishRuns.length}
					<details class="group border-t border-border">
						<summary class="flex cursor-pointer select-none items-center gap-2 px-4 py-3">
							<h2 class="mono-label text-muted-foreground">Publish history</h2>
							<span class="text-xs tabular-nums text-muted-foreground">{publishRuns.length}</span>
						</summary>
						<ul class="flex flex-col gap-2.5 border-t border-border p-4">
							{#each publishRuns as r (r.id)}
								<li class="flex flex-col gap-1.5 text-xs">
									<span class="flex flex-wrap items-center gap-2">
										<StatusBadge status={r.status} />
										<span class="text-muted-foreground">{r.mode}</span>
										{#if r.responseStatus}
											<span class="tabular-nums text-muted-foreground">HTTP {r.responseStatus}</span>
										{/if}
									</span>
									<span class="flex flex-wrap items-center justify-between gap-2">
										<span class="whitespace-nowrap text-muted-foreground">{locDt(r.created)}</span>
										<span class="flex shrink-0 items-center gap-1.5">
											{#if r.wordpressUrl}
												<a href={r.wordpressUrl} target="_blank" rel="noopener" class="text-primary underline-offset-4 hover:underline" dir="ltr">Post {r.wordpressPostId}</a>
											{/if}
											{#if r.status === "failed"}
												<Button variant="ghost" size="xs" onclick={() => void retryRun(String(r.id))}>Retry</Button>
											{/if}
										</span>
									</span>
								</li>
							{/each}
						</ul>
					</details>
				{/if}
			</aside>
		</div>
	</div>
{/if}

{#snippet sectionBadge(s: Record<string, any>)}
	{#if s.status === "generating"}
		<span class="inline-flex items-center gap-1.5 text-xs font-medium text-warning">
			<LoaderCircle class="size-3 animate-spin" />
			Generating{#if s.model} <span class="font-mono" dir="ltr">{s.model}</span>{/if}
		</span>
	{:else if s.status === "pending"}
		<span class="inline-flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
			<span class="size-1.5 rounded-full bg-warning" aria-hidden="true"></span>
			Queued
		</span>
	{:else if s.status === "failed"}
		<span class="inline-flex items-center gap-1.5 text-xs font-medium text-destructive">
			<span class="size-1.5 rounded-full bg-destructive" aria-hidden="true"></span>
			Failed
		</span>
	{:else}
		<span class="inline-flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
			<span class="size-1.5 rounded-full bg-success" aria-hidden="true"></span>
			Done{#if s.generationLatency} · {toInt(s.generationLatency)}ms{/if}
		</span>
	{/if}
{/snippet}
