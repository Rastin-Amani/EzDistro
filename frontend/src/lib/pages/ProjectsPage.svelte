<script lang="ts">
	import { onDestroy } from "svelte";
	import { ArrowRight, Plus, FolderOpen } from "@lucide/svelte";
	import { Button } from "$lib/components/ui/button";
	import { Input } from "$lib/components/ui/input";
	import { Label } from "$lib/components/ui/label";
	import * as Collapsible from "$lib/components/ui/collapsible";
	import PageHeader from "$lib/components/app/PageHeader.svelte";
	import Modal from "$lib/components/app/Modal.svelte";
	import SelectField from "$lib/components/app/SelectField.svelte";
	import { getPage, runAction, isErrorEnvelope } from "$lib/api";
	import { onRefresh, setShellContext } from "$lib/store.svelte";
	import { router } from "$lib/router.svelte";
	import { listOf, toInt, toOptions } from "$lib/format";

	let ctx = $state<Record<string, any> | null>(null);
	let loadError = $state(false);
	let seq = 0;

	let modalOpen = $state(false);
	let saving = $state(false);
	let formError = $state("");
	let form = $state({ name: "", slug: "", source_project_id: "" });
	let advancedOpen = $state(false);

	async function load() {
		const mySeq = ++seq;
		const env = await getPage("/projects" + router.search);
		if (mySeq !== seq) return;
		if (env.kind === "template") {
			ctx = env.context ?? {};
			setShellContext(ctx);
			loadError = false;
		} else if (env.kind === "redirect") {
			/* handled */
		} else {
			loadError = true;
		}
	}

	$effect(() => {
		void router.url;
		void load();
	});

	const off = onRefresh(() => void load());
	onDestroy(off);

	let projects = $derived(listOf<Record<string, any>>(ctx?.projects));
	let cloneOptions = $derived(toOptions(ctx?.clone_options));
	let publishedTotal = $derived(projects.reduce((sum, p) => sum + toInt(p.published), 0));
	let reviewTotal = $derived(projects.reduce((sum, p) => sum + toInt(p.review), 0));
	let writingTotal = $derived(projects.reduce((sum, p) => sum + toInt(p.writing), 0));
	let attentionTotal = $derived(projects.reduce((sum, p) => sum + toInt(p.attention), 0));

	function openCreate() {
		form = { name: "", slug: "", source_project_id: "" };
		formError = "";
		advancedOpen = false;
		modalOpen = true;
	}

	async function createProject(event: SubmitEvent) {
		event.preventDefault();
		if (saving) return;
		if (!form.name.trim()) {
			formError = "Enter a website name.";
			return;
		}
		saving = true;
		formError = "";
		const env = await runAction("/projects", form);
		saving = false;
		if (isErrorEnvelope(env)) {
			formError = env.kind === "error" ? env.message || "Could not create website." : "Could not create website.";
			return;
		}
		modalOpen = false;
	}

	function statusText(p: Record<string, any>): string {
		return p.status === "inactive" ? "Paused" : "Active";
	}

	function projectNote(p: Record<string, any>) {
		if (toInt(p.attention)) {
			return {
				label: "Needs attention",
				dot: "bg-warning",
				text: `${p.attention} ${toInt(p.attention) === 1 ? "task" : "tasks"} could not finish.`,
			};
		}
		if (toInt(p.review)) {
			return {
				label: "Ready for you",
				dot: "bg-primary",
				text: `${p.review} ${toInt(p.review) === 1 ? "article" : "articles"} to review or publish.`,
			};
		}
		if (toInt(p.writing)) {
			return {
				label: "Writing",
				dot: "bg-primary",
				text: `${p.writing} ${toInt(p.writing) === 1 ? "article" : "articles"} in progress.`,
			};
		}
		if (toInt(p.planned)) {
			return {
				label: "Plan ready",
				dot: "bg-muted-foreground/50",
				text: `${p.planned} ${toInt(p.planned) === 1 ? "idea" : "ideas"} waiting to be written.`,
			};
		}
		return {
			label: "Plan your next article",
			dot: "bg-muted-foreground/50",
			text: "Find an idea to add to your content plan.",
		};
	}

	function noteHref(p: Record<string, any>): string {
		if (toInt(p.attention)) return `/jobs?project=${p.id}&status=failed`;
		if (toInt(p.review) || toInt(p.writing)) return `/projects/${p.id}?tab=articles`;
		return `/projects/${p.id}?tab=topics`;
	}
</script>

<PageHeader title="Websites" subtitle="A workspace for every website. Pick up where you left off.">
	<Button onclick={openCreate}>
		<Plus class="size-4" />
		Add website
	</Button>
</PageHeader>

{#if loadError && !ctx}
	<div class="surface border-destructive/25 bg-destructive/5 p-5 text-sm" role="alert">
		<p class="font-semibold">Could not load your websites.</p>
		<Button variant="outline" size="sm" class="mt-3" onclick={() => void load()}>Try again</Button>
	</div>
{:else if !ctx}
	<div class="animate-pulse-soft space-y-3" aria-busy="true">
		<div class="h-8 w-1/2 rounded-lg bg-muted"></div>
		{#each [1, 2, 3] as i (i)}
			<div class="h-24 rounded-xl border border-border bg-card"></div>
		{/each}
	</div>
{:else if projects.length}
	<div class="mb-3 flex flex-wrap items-center justify-between gap-x-4 gap-y-1.5">
		<p class="text-xs text-muted-foreground">
			<span class="font-semibold tabular-nums text-foreground">{projects.length}</span>
			{projects.length === 1 ? "website" : "websites"}
			<span class="mx-1.5" aria-hidden="true">·</span>
			<span class="tabular-nums">{publishedTotal} published</span>
			{#if reviewTotal}
				<span class="mx-1.5" aria-hidden="true">·</span>
				<span class="tabular-nums text-foreground">{reviewTotal} to review</span>
			{/if}
			{#if writingTotal}
				<span class="mx-1.5" aria-hidden="true">·</span>
				<span class="tabular-nums">{writingTotal} writing</span>
			{/if}
		</p>
		{#if attentionTotal}
			<a href="/jobs?status=failed" class="text-xs tabular-nums text-warning underline-offset-4 hover:underline">
				{attentionTotal} {attentionTotal === 1 ? "task needs" : "tasks need"} attention
			</a>
		{/if}
	</div>

	<ul class="surface divide-y divide-border overflow-hidden">
		{#each projects as p (p.id)}
			{@const note = projectNote(p)}
			<li class="px-4 py-4 transition-colors hover:bg-muted/30 sm:px-5">
				<div class="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between lg:gap-6">
					<div class="flex min-w-0 items-start gap-3">
						<span
							class="grid size-10 flex-none place-items-center rounded-lg bg-foreground text-sm font-bold uppercase text-background"
							aria-hidden="true"
						>
							{String(p.name || "?").slice(0, 1)}
						</span>
						<div class="min-w-0">
							<div class="flex flex-wrap items-center gap-x-2.5 gap-y-1">
								<h2 class="min-w-0 truncate text-[0.9375rem] font-semibold tracking-[-0.012em]">
									<a href={`/projects/${p.id}?tab=overview`} class="rounded-sm underline-offset-4 hover:underline">{p.name}</a>
								</h2>
								<span class="inline-flex flex-none items-center gap-1.5 text-xs text-muted-foreground">
									<span class={`size-1.5 rounded-full ${p.status === "inactive" ? "bg-muted-foreground/50" : "bg-success"}`} aria-hidden="true"></span>
									{statusText(p)}
								</span>
							</div>
							<p class="mt-0.5 truncate font-mono text-xs text-muted-foreground" title={p.slug} dir="ltr">{p.slug}</p>
							<p class="mt-1.5 flex flex-wrap items-center gap-x-1.5 text-xs leading-relaxed text-muted-foreground">
								<span class={`size-1.5 flex-none rounded-full ${note.dot}`} aria-hidden="true"></span>
								<span class="font-medium text-foreground">{note.label}</span>
								<span aria-hidden="true">·</span>
								<span>{note.text}</span>
							</p>
						</div>
					</div>

					<div class="flex flex-wrap items-center justify-between gap-x-5 gap-y-3 sm:ps-[3.25rem] lg:flex-none lg:justify-end lg:ps-0">
						<dl class="grid grid-cols-4 gap-x-5 text-start sm:gap-x-7">
							<div>
								<dt class="mono-label text-muted-foreground">Published</dt>
								<dd class="mt-1 text-sm font-semibold tabular-nums">{toInt(p.published)}</dd>
							</div>
							<div>
								<dt class="mono-label text-muted-foreground">Writing</dt>
								<dd class="mt-1 text-sm font-semibold tabular-nums">{toInt(p.writing)}</dd>
							</div>
							<div>
								<dt class="mono-label text-muted-foreground">Review</dt>
								<dd class="mt-1 text-sm font-semibold tabular-nums">{toInt(p.review)}</dd>
							</div>
							<div>
								<dt class="mono-label text-muted-foreground">Planned</dt>
								<dd class="mt-1 text-sm font-semibold tabular-nums">{toInt(p.planned)}</dd>
							</div>
						</dl>
						<Button variant="outline" size="sm" href={noteHref(p)} class="flex-none bg-card">
							{toInt(p.attention) ? "Check activity" : "Open website"}
							<ArrowRight class="size-3.5" />
						</Button>
					</div>
				</div>
			</li>
		{/each}
	</ul>

	<button
		type="button"
		onclick={openCreate}
		class="mt-3 inline-flex items-center gap-2 rounded-lg px-1 py-1 text-sm font-medium text-muted-foreground underline-offset-4 transition-colors hover:text-foreground hover:underline"
	>
		<Plus class="size-4" aria-hidden="true" />
		Add another website
	</button>
{:else}
	<section class="surface flex flex-col items-start p-6 sm:p-10">
		<span class="grid size-10 place-items-center rounded-lg border border-border bg-muted/40 text-muted-foreground" aria-hidden="true">
			<FolderOpen class="size-5" strokeWidth={1.75} />
		</span>
		<h2 class="mt-4 text-xl font-semibold tracking-[-0.02em]">Your first website starts here</h2>
		<p class="mt-1.5 max-w-md text-sm leading-relaxed text-muted-foreground">
			Add its name, connect your services, and start building a content plan.
		</p>
		<Button size="sm" class="mt-5" onclick={openCreate}>
			<Plus class="size-3.5" />
			Add website
		</Button>
	</section>
{/if}

<Modal bind:open={modalOpen} title="Add a website" description="Connect WordPress and your writing services after this step.">
	<form onsubmit={createProject} class="flex flex-col gap-4">
		<div class="flex flex-col gap-1.5">
			<Label for="project-name">Website name <span class="text-destructive">*</span></Label>
			<Input id="project-name" bind:value={form.name} placeholder="Your business name" required autocomplete="off" />
		</div>

		<Collapsible.Root bind:open={advancedOpen} class="rounded-lg border border-border bg-muted/30">
			<Collapsible.Trigger class="flex w-full items-center justify-between px-3.5 py-2.5 text-sm font-medium">
				Optional setup
				<span class="text-muted-foreground">{advancedOpen ? "−" : "+"}</span>
			</Collapsible.Trigger>
			<Collapsible.Content>
				<div class="flex flex-col gap-4 border-t border-border p-3.5">
					<div class="flex flex-col gap-1.5">
						<Label for="project-slug">Internal address label</Label>
						<Input id="project-slug" bind:value={form.slug} autocomplete="off" />
						<p class="text-xs leading-relaxed text-muted-foreground">Leave empty to create this automatically.</p>
					</div>
					<div class="flex flex-col gap-1.5">
						<Label>Copy setup from another website</Label>
						<SelectField bind:value={form.source_project_id} options={cloneOptions} placeholder="Start empty" />
						<p class="text-xs leading-relaxed text-muted-foreground">
							Copies models and AI connections, not content or the WordPress site connection.
						</p>
					</div>
				</div>
			</Collapsible.Content>
		</Collapsible.Root>

		{#if formError}
			<p class="rounded-lg border border-destructive/25 bg-destructive/5 px-3 py-2 text-sm text-destructive" role="alert">{formError}</p>
		{/if}

		<div class="flex justify-end gap-2 pt-1">
			<Button type="button" variant="ghost" onclick={() => (modalOpen = false)}>Cancel</Button>
			<Button type="submit" disabled={saving}>{saving ? "Adding…" : "Add website"}</Button>
		</div>
	</form>
</Modal>
