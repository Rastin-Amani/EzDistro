<script lang="ts">
	import { onDestroy } from "svelte";
	import {
		ArrowLeft,
		Ellipsis,
		LoaderCircle,
		ChevronUp,
		ChevronDown,
		X,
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

	const EYEBROW: Record<string, string> = {
		review: "Write · Review",
		approved: "Write · Approved",
		publishing: "Write · Publishing",
		published: "Write · Published",
		generating: "Write · Writing",
		failed: "Write · Failed",
	};
	let eyebrow = $derived(EYEBROW[String(article?.status || "")] ?? "Write · Draft");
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
		await act(`${baseUrl}/sections/${s.id}`, {
			heading: String(fd.get("heading") ?? ""),
			keyword: String(fd.get("keyword") ?? ""),
			content_brief: String(fd.get("content_brief") ?? ""),
			content: String(fd.get("content") ?? ""),
		});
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
	<div class="animate-pulse-soft grid gap-4 lg:grid-cols-[minmax(0,1fr)_22rem]" aria-busy="true">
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
	<div id="workspace-page" class="flex flex-col gap-4">
		<header class="flex flex-wrap items-start justify-between gap-x-6 gap-y-3 motion-safe:animate-rise">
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
					<p class="mono-label text-muted-foreground">{eyebrow}</p>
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
							<button {...props} type="button" class="inline-flex size-8 items-center justify-center rounded-[10px] text-foreground/80 transition-colors hover:bg-muted hover:text-foreground" aria-label="More actions">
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
		</header>

		{#if status === "generating"}
			<div class="flex items-start gap-3 rounded-xl border border-info/30 bg-info/10 px-4 py-3" role="status">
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

		<div class="grid grid-cols-1 items-start gap-4 lg:grid-cols-[minmax(0,1fr)_22rem] 2xl:grid-cols-[15rem_minmax(0,1fr)_22rem]">
			<!-- Writing surface -->
			<section class="order-1 flex min-w-0 flex-col gap-4 lg:col-start-1 lg:row-start-1 2xl:col-start-2">
				{#if !sections.length}
					<Empty title="No sections yet" hint="Generate the outline first." />
				{/if}

				{#each sections as s, index (s.id)}
					{@const sectionGenerating = ["pending", "generating"].includes(String(s.status))}
					<div class="surface min-w-0 overflow-hidden" id={`section-${s.id}`}>
						<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
							<h3 class="flex min-w-0 items-center gap-2 text-sm font-bold">
								<span class="text-xs tabular-nums text-muted-foreground">{index + 1}.</span>
								<span class="truncate">{s.heading}</span>
							</h3>
							<span class="flex-none"> {@render sectionBadge(s)} </span>
						</div>

						<form onsubmit={(e) => void saveSection(e, s)} class="flex flex-col gap-4 p-5">
							{#if sectionGenerating}
								<div class="flex flex-wrap items-center gap-x-2 gap-y-1 rounded-[10px] border border-warning/20 bg-warning/5 px-2.5 py-1.5 text-xs">
									{@render sectionBadge(s)}
									<span class="text-muted-foreground">Writing this section — saving is disabled until it finishes.</span>
								</div>
							{/if}

							<label class="flex min-w-0 flex-col gap-1">
								<span class="truncate text-xs font-medium">Section heading</span>
								<Input id={`section-heading-${s.id}`} name="heading" value={s.heading ?? ""} />
							</label>

							<label class="flex min-w-0 flex-col gap-1">
								<span class="truncate text-xs font-medium">Keyword</span>
								<Input id={`section-keyword-${s.id}`} name="keyword" value={s.keyword ?? ""} />
							</label>

							<label class="flex min-w-0 flex-col gap-1">
								<span class="truncate text-xs font-medium">Content brief</span>
								<Textarea id={`section-brief-${s.id}`} name="content_brief" rows={3} value={s.contentBrief || ""} />
							</label>

							<label class="flex min-w-0 flex-col gap-1">
								<span class="truncate text-xs font-medium">HTML content</span>
								<Textarea
									id={`section-content-${s.id}`}
									name="content"
									class="min-h-40 font-mono text-xs"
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
								<div class="flex gap-2">
									<Button variant="ghost" size="sm" onclick={() => void regenerateSection(String(s.id))}>Regenerate</Button>
									<Button type="submit" size="sm" disabled={sectionGenerating}>Save section</Button>
								</div>
							</div>
						</form>
					</div>
				{/each}

				<!-- Images pane -->
				<div class="surface min-w-0 overflow-hidden" id="images-pane">
					<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
						<div class="flex items-center gap-2">
							<h2 class="mono-label text-muted-foreground">Article images</h2>
							{#if plan}
								<Badge variant="secondary" class="bg-secondary text-secondary-foreground">v{toInt(article.imagePlanVersion, 1)}</Badge>
							{/if}
						</div>
						<Button variant="ghost" size="sm" onclick={() => void queueImagePlan()}>Image plan</Button>
					</div>

					<div class="flex flex-col gap-4 p-5">
						{#if !plan}
							<div class="flex flex-col items-center justify-center gap-3 py-6 text-center">
								<p class="font-bold text-foreground/80">The image plan has not been created</p>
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
							<div class="flex flex-col gap-3 rounded-xl border border-border p-3" data-image-slot={slot.key}>
								<div class="flex items-center justify-between gap-2">
									<div class="flex min-w-0 items-center gap-2">
										<Badge variant="secondary" class={isCover ? "bg-primary/10 text-primary" : "bg-secondary text-secondary-foreground"}>
											{isCover ? "Article cover" : "In-text image"}
										</Badge>
										{#if row}
											<StatusBadge status={row.status} class="h-5 px-2 text-[0.6875rem]" />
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
									<figure class="flex flex-col gap-1">
										<img
											src={imageUrl(row)}
											alt={row.altText || spec?.alt_text || ""}
											width={row.width || undefined}
											height={row.height || undefined}
											class="w-full rounded-[10px] border border-border/50 object-cover"
											loading={isCover ? undefined : "lazy"}
											decoding="async"
										/>
										{#if row.caption}
											<figcaption class="text-xs text-muted-foreground">{row.caption}</figcaption>
										{/if}
									</figure>
								{:else if row && row.status === "failed" && row.error}
									<div class="rounded-[10px] bg-destructive/10 p-2 text-xs leading-relaxed text-destructive">
										<span class="font-bold">Error ({row.error.category || "unknown"}):</span>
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
									<details class="rounded-[10px] bg-muted/40 px-3 py-2">
										<summary class="cursor-pointer select-none text-xs text-muted-foreground">Image prompt</summary>
										<div class="mt-2 flex flex-col gap-1.5 text-xs leading-relaxed text-foreground/80">
											<p dir="auto" class="whitespace-pre-wrap">{spec.prompt}</p>
											{#if spec.alt_text}
												<p><span class="font-bold">Alt text:</span> {spec.alt_text}</p>
											{/if}
											{#if spec.caption}
												<p><span class="font-bold">Description:</span> {spec.caption}</p>
											{/if}
										</div>
									</details>
								{/if}

								<div class="flex flex-wrap items-center gap-2">
									{#if !row || row.status === "failed"}
										<Button size="xs" onclick={() => void generateImage(slot)}>Image generation</Button>
									{:else if row.status === "ready"}
										<Button variant="ghost" size="xs" onclick={() => void regenerateImage(row)}>Regenerate</Button>
										<Button variant="ghost" size="xs" title="Re-optimize with the current settings (format/dimensions)" onclick={() => void optimizeImage(row)}>Re-optimize</Button>
										<Button variant="ghost" size="xs" title="Upload to WordPress (existing media is reused on repeats)" onclick={() => void publishImage(row, isCover)}>Upload to WordPress</Button>
									{:else}
										<span class="text-xs text-muted-foreground">Processing…</span>
									{/if}

									{#if row?.wordpressMediaId}
										<Badge variant="secondary" class="bg-secondary text-secondary-foreground" title={row.wordpressUrl}>WP #{row.wordpressMediaId}</Badge>
									{/if}
								</div>

								{#if row && row.status === "ready"}
									<form onsubmit={(e) => void saveImageMeta(e, row)} class="grid items-end gap-2 sm:grid-cols-2">
										<label class="flex min-w-0 flex-col gap-1">
											<span class="truncate text-xs font-bold">Alt text</span>
											<Input
												name="alt_text"
												dir="auto"
												maxlength={300}
												value={row.altText || spec?.alt_text || ""}
												placeholder="A natural image description for search engines"
											/>
										</label>
										<label class="flex min-w-0 flex-col gap-1">
											<span class="truncate text-xs font-bold">Caption — optional</span>
											<Input name="caption" dir="auto" maxlength={300} value={row.caption || spec?.caption || ""} />
										</label>
										<div>
											<Button type="submit" variant="ghost" size="sm">Save info</Button>
										</div>
									</form>
								{/if}

								{#if versions.length > 1}
									<details class="rounded-[10px] bg-muted/30 px-3 py-2">
										<summary class="cursor-pointer select-none text-xs text-muted-foreground">Versions ({versions.length})</summary>
										<div class="mt-2 flex flex-col gap-2">
											{#each versions as v (v.id)}
												<div class="flex items-center justify-between gap-2 text-xs" data-image-version={v.id}>
													<div class="flex min-w-0 items-center gap-2">
														<span class="font-bold tabular-nums">v{toInt(v.version)}</span>
														<StatusBadge status={v.status} class="h-5 px-2 text-[0.6875rem]" />
														{#if v.provider}
															<span class="text-muted-foreground">{v.provider}/{v.model}</span>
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
															<Badge variant="secondary" class="bg-success/12 text-success text-[0.6875rem]">Active</Badge>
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
				</div>
			</section>

			<!-- Outline -->
			<aside class="order-2 min-w-0 lg:col-span-2 lg:col-start-1 lg:row-start-2 2xl:col-span-1 2xl:col-start-1 2xl:row-start-1 2xl:sticky 2xl:top-16">
				<div class="surface min-w-0 overflow-hidden">
					<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
						<h2 class="mono-label text-muted-foreground">Outline</h2>
						<Badge variant="secondary" class="bg-secondary text-secondary-foreground text-[0.6875rem] tabular-nums">{sections.length}</Badge>
					</div>
					<div class="flex flex-col gap-1.5 p-3">
						{#each sections as s, index (s.id)}
							<div class={`flex flex-col gap-1 rounded-[10px] border border-border p-2 ${s.status === "generating" ? "bg-primary/5" : ""}`}>
								<div class="flex items-center justify-between gap-1">
									<span class="truncate text-xs font-semibold">{index + 1}. {s.heading}</span>
									<StatusBadge status={s.status} class="h-5 shrink-0 px-2 text-[0.6875rem]" />
								</div>
								<div class="flex items-center gap-1">
									<a href={`#section-${s.id}`} class="inline-flex h-6 items-center rounded-lg px-2 text-xs font-medium text-muted-foreground hover:bg-muted hover:text-foreground" title="Jump to section">View</a>
									<Button variant="ghost" size="xs" class="h-6 px-1.5" disabled={index === 0} title="Move up" aria-label="Move up" onclick={() => void moveSection(index, "up")}>
										<ChevronUp class="size-3.5" />
									</Button>
									<Button variant="ghost" size="xs" class="h-6 px-1.5" disabled={index === sections.length - 1} title="Move down" aria-label="Move down" onclick={() => void moveSection(index, "down")}>
										<ChevronDown class="size-3.5" />
									</Button>
									<Button variant="ghost" size="xs" class="h-6 px-1.5 text-destructive hover:text-destructive" title="Delete" aria-label="Delete section" onclick={() => void deleteSection(index)}>
										<X class="size-3.5" />
									</Button>
								</div>
							</div>
						{:else}
							<p class="py-2 text-center text-xs text-muted-foreground">No sections yet.</p>
						{/each}

						<details class="rounded-[10px] border border-dashed border-border p-2" bind:open={addOpen}>
							<summary class="cursor-pointer text-xs text-muted-foreground">+ Add section</summary>
							<form onsubmit={addSection} class="mt-2 flex flex-col gap-1.5">
								<Input name="heading" class="h-8 text-xs" placeholder="Section heading" aria-label="New section heading" required bind:value={newHeading} />
								<Textarea name="content_brief" class="min-h-16 text-xs" rows={2} placeholder="Content brief" aria-label="New section content brief" bind:value={newBrief} />
								<Button type="submit" size="xs">Add</Button>
							</form>
						</details>
					</div>
				</div>
			</aside>

			<!-- Context -->
			<aside class="order-3 flex min-w-0 flex-col gap-4 lg:col-start-2 lg:row-start-1 2xl:col-start-3 2xl:sticky 2xl:top-16">
				<section class="surface min-w-0 overflow-hidden">
					<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
						<h2 class="mono-label text-muted-foreground">Title and meta</h2>
					</div>
					<form onsubmit={saveMeta} class="flex flex-col gap-4 p-5">
						<label class="flex min-w-0 flex-col gap-1">
							<span class="truncate text-xs font-medium">Title</span>
							<Input
								id="article-meta-title"
								name="title"
								dir="auto"
								bind:value={metaTitle}
								oninput={() => (metaDirty = true)}
							/>
						</label>
						<label class="flex min-w-0 flex-col gap-1">
							<span class="truncate text-xs font-medium">Meta description</span>
							<Textarea
								id="article-meta-description"
								name="meta_description"
								rows={3}
								dir="auto"
								bind:value={metaDescription}
								oninput={() => (metaDirty = true)}
							/>
						</label>
						<Button type="submit" size="sm" class="self-end">Save</Button>
					</form>
				</section>

				<section class={`surface min-w-0 overflow-hidden ${validation && !validation.ok ? "border-destructive/40" : ""}`}>
					<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
						<h2 class="mono-label text-muted-foreground">Checks</h2>
						{#if validation}
							{#if validation.ok}
								<Badge variant="secondary" class="bg-success/12 text-success">Passed</Badge>
							{:else}
								<Badge variant="secondary" class="bg-destructive/10 text-destructive">
									{validationIssues.length} {validationIssues.length === 1 ? "issue" : "issues"}
								</Badge>
							{/if}
						{/if}
					</div>
					<div class="p-5 text-xs">
						{#if !validation}
							<p class="text-muted-foreground">Not validated yet — checks run when the article is reviewed.</p>
						{:else if validation.ok}
							<p class="text-muted-foreground">All checks passed.</p>
						{:else}
							<ul class="flex flex-col gap-1.5">
								{#each validationIssues as issue, i (i)}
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
						{/if}
						{#if validation?.stats}
							<p class="mt-2 border-t border-border pt-2 text-muted-foreground">
								{toInt(validation.stats.words)} words · {toInt(validation.stats.sections)} sections · minimum {toInt(validation.stats.min_words)}
							</p>
						{/if}
					</div>
				</section>

				<section class="surface min-w-0 overflow-hidden">
					<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
						<h2 class="mono-label text-muted-foreground">Article</h2>
					</div>
					<dl class="flex flex-col gap-1.5 p-5 text-xs">
						<div class="flex items-baseline justify-between gap-3">
							<dt class="shrink-0 text-muted-foreground">SEO score</dt>
							<dd class="min-w-0 break-words text-end font-bold text-primary">{toInt(article.seoScore)}/100</dd>
						</div>
						<div class="flex items-baseline justify-between gap-3">
							<dt class="shrink-0 text-muted-foreground">Outline version</dt>
							<dd class="min-w-0 break-words text-end">v{toInt(article.outlineVersion)}</dd>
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

				<section class="surface min-w-0 overflow-hidden">
					<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
						<h2 class="mono-label text-muted-foreground">Internal links</h2>
					</div>
					<div class="p-5 text-xs">
						{#if internalLinks.length}
							<ul class="flex flex-col gap-1">
								{#each internalLinks as link, i (link.url ?? i)}
									<li class="truncate">
										<a href={link.url} target="_blank" rel="noopener" class="text-primary hover:underline" dir="ltr">{link.title}</a>
									</li>
								{/each}
							</ul>
						{:else}
							<Empty compact title="No internal links" hint="Review the article to collect them." />
						{/if}
					</div>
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
										<StatusBadge status={r.status} class="h-5 px-2 text-[0.6875rem]" />
										<Badge variant="secondary" class="bg-secondary text-secondary-foreground text-[0.6875rem]">{r.mode}</Badge>
										{#if r.responseStatus}
											<span class="tabular-nums text-muted-foreground">HTTP {r.responseStatus}</span>
										{/if}
									</span>
									<span class="flex shrink-0 items-center gap-1.5">
										<span class="whitespace-nowrap text-muted-foreground">{locDt(r.created)}</span>
										{#if r.wordpressUrl}
											<a href={r.wordpressUrl} target="_blank" rel="noopener" class="text-primary hover:underline" dir="ltr">Post {r.wordpressPostId}</a>
										{/if}
										{#if r.status === "failed"}
											<Button variant="ghost" size="xs" onclick={() => void retryRun(String(r.id))}>Retry</Button>
										{/if}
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
		<Badge variant="secondary" class="bg-warning/15 text-warning">
			<LoaderCircle class="size-3 animate-spin" />
			Generating{#if s.model} — <span class="font-mono" dir="ltr">{s.model}</span>{/if}
		</Badge>
	{:else if s.status === "pending"}
		<Badge variant="secondary" class="bg-info/10 text-info">Queued — waiting for provider</Badge>
	{:else if s.status === "failed"}
		<Badge variant="secondary" class="bg-destructive/10 text-destructive">Failed</Badge>
	{:else}
		<Badge variant="secondary" class="bg-success/12 text-success">Done{#if s.generationLatency} — {toInt(s.generationLatency)}ms{/if}</Badge>
	{/if}
{/snippet}
