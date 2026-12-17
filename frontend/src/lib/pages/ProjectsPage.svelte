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
	import { Badge } from "$lib/components/ui/badge";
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
			return { badge: "Needs attention", badgeClass: "border-warning/20 bg-warning/12 text-warning", text: `${p.attention} ${toInt(p.attention) === 1 ? "task" : "tasks"} could not finish.` };
		}
		if (toInt(p.review)) {
			return { badge: "Ready for you", badgeClass: "border-primary/15 bg-primary/10 text-primary", text: `${p.review} ${toInt(p.review) === 1 ? "article" : "articles"} to review or publish.` };
		}
		if (toInt(p.writing)) {
			return { badge: "Writing", badgeClass: "border-primary/15 bg-primary/10 text-primary", text: `${p.writing} ${toInt(p.writing) === 1 ? "article" : "articles"} in progress.` };
		}
		if (toInt(p.planned)) {
			return { badge: "Plan ready", badgeClass: "border-border bg-muted text-muted-foreground", text: `${p.planned} ${toInt(p.planned) === 1 ? "idea" : "ideas"} waiting to be written.` };
		}
		return { badge: "Plan your next article", badgeClass: "border-border bg-muted text-muted-foreground", text: "Find an idea to add to your content plan." };
	}
</script>

<PageHeader title="Websites" subtitle="A workspace for every website. Pick up where you left off." eyebrow="Workspace">
	<Button onclick={openCreate}>
		<Plus class="size-4" />
		Add website
	</Button>
</PageHeader>

{#if loadError && !ctx}
	<div class="surface border-destructive/25 bg-destructive/5 p-5 text-sm">
		<p class="font-semibold">Could not load your websites.</p>
		<Button variant="outline" size="sm" class="mt-3" onclick={() => void load()}>Try again</Button>
	</div>
{:else if !ctx}
	<div class="grid animate-pulse-soft gap-4 sm:grid-cols-2 xl:grid-cols-3" aria-busy="true">
		{#each [1, 2, 3] as i (i)}
			<div class="h-72 rounded-[18px] border border-border bg-card"></div>
		{/each}
	</div>
{:else if projects.length}
	<div class="mb-4 flex flex-wrap items-center justify-between gap-x-4 gap-y-1.5 border-b border-border pb-3">
		<h2 class="mono-label text-muted-foreground">Your workspaces</h2>
		<p class="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-xs text-muted-foreground">
			<span class="font-medium text-foreground">{projects.length} {projects.length === 1 ? "website" : "websites"}</span>
			<span aria-hidden="true">·</span>
			<span class="tabular-nums">{publishedTotal} published</span>
			{#if writingTotal}
				<span aria-hidden="true">·</span>
				<span class="tabular-nums text-primary">{writingTotal} writing</span>
			{/if}
			{#if attentionTotal}
				<span aria-hidden="true">·</span>
				<span class="tabular-nums text-warning">{attentionTotal} need attention</span>
			{/if}
		</p>
	</div>
	<div class="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
		{#each projects as p (p.id)}
			{@const note = projectNote(p)}
			{@const urgent = toInt(p.attention) > 0}
			<article class="surface card-lift group relative flex min-w-0 flex-col overflow-hidden p-5 sm:p-6">
				<span class="absolute inset-x-0 top-0 h-[3px] bg-gradient-to-r from-primary via-primary to-transparent opacity-0 transition-opacity duration-200 group-hover:opacity-100" aria-hidden="true"></span>

				<div class="flex items-start justify-between gap-3">
					<span
						class="relative grid size-11 flex-none place-items-center overflow-hidden rounded-[14px] bg-foreground text-base font-extrabold text-background shadow-[inset_0_1px_0_rgb(255_255_255/0.18)]"
						aria-hidden="true"
					>
						<span class="absolute inset-0 bg-[radial-gradient(90%_90%_at_20%_0%,color-mix(in_oklab,var(--primary)_55%,transparent),transparent_70%)] opacity-60"></span>
						<span class="relative">{String(p.name || "?").slice(0, 1)}</span>
					</span>
					<Badge
						variant="secondary"
						class={p.status === "inactive" ? "border-border bg-muted text-muted-foreground" : "border-success/15 bg-success/10 text-success"}
					>
						<span class={`size-1.5 rounded-full ${p.status === "inactive" ? "bg-muted-foreground/60" : "bg-success"}`} aria-hidden="true"></span>
						{statusText(p)}
					</Badge>
				</div>

				<h3 class="mt-5 min-w-0 text-xl font-extrabold leading-tight tracking-[-0.03em]">
					<a href={`/projects/${p.id}?tab=overview`} class="line-clamp-2 transition-colors hover:text-primary">{p.name}</a>
				</h3>
				<p class="mt-1.5 truncate font-mono text-[0.7rem] tracking-[0.02em] text-muted-foreground" title={p.slug}>{p.slug}</p>

				<dl class="mt-5 grid grid-cols-3 divide-x divide-border rounded-[12px] border border-border bg-muted/25 py-2.5">
					<div class="flex flex-col items-center gap-0.5 px-2">
						<dt class="mono-label text-[0.58rem] text-muted-foreground">Published</dt>
						<dd class="text-lg font-extrabold leading-tight tracking-[-0.03em] tabular-nums">{toInt(p.published)}</dd>
					</div>
					<div class="flex flex-col items-center gap-0.5 px-2">
						<dt class="mono-label text-[0.58rem] text-muted-foreground">Writing</dt>
						<dd class="text-lg font-extrabold leading-tight tracking-[-0.03em] tabular-nums">{toInt(p.writing)}</dd>
					</div>
					<div class="flex flex-col items-center gap-0.5 px-2">
						<dt class="mono-label text-[0.58rem] text-muted-foreground">To review</dt>
						<dd class="text-lg font-extrabold leading-tight tracking-[-0.03em] tabular-nums">{toInt(p.review)}</dd>
					</div>
				</dl>

				<div class="mt-4 flex items-start gap-2.5">
					<Badge variant="secondary" class={`mt-0.5 h-5 flex-none border px-2 text-[0.68rem] ${note.badgeClass}`}>{note.badge}</Badge>
					<p class="min-w-0 text-[0.8125rem] leading-relaxed text-muted-foreground">{note.text}</p>
				</div>

				<div class="mt-5 flex items-center justify-between gap-2 border-t border-border pt-4">
					<span class="text-xs tabular-nums text-muted-foreground">{toInt(p.planned)} {toInt(p.planned) === 1 ? "idea" : "ideas"} planned</span>
					<a
						href={`/projects/${p.id}?tab=overview`}
						class="group/link inline-flex items-center gap-1.5 rounded-lg text-[0.8125rem] font-semibold text-foreground transition-colors hover:text-primary"
						aria-label={`Open ${p.name}`}
					>
						{urgent ? "Check activity" : "Open website"}
						<ArrowRight class="size-3.5 transition-transform duration-150 group-hover/link:translate-x-0.5" aria-hidden="true" />
					</a>
				</div>
			</article>
		{/each}

		<button
			type="button"
			onclick={openCreate}
			class="group flex min-h-[16rem] flex-col items-center justify-center gap-3 rounded-[18px] border border-dashed border-border bg-muted/15 p-6 text-center transition-[border-color,background-color,transform] duration-150 hover:border-primary/40 hover:bg-primary/[0.04] active:scale-[0.995] sm:col-span-2 sm:min-h-0 sm:flex-row sm:gap-4 sm:p-5 sm:text-start xl:col-span-3"
		>
			<span class="grid size-11 flex-none place-items-center rounded-[14px] border border-border bg-card text-muted-foreground shadow-[var(--shadow-card)] transition-colors group-hover:border-primary/30 group-hover:text-primary" aria-hidden="true">
				<Plus class="size-[1.15rem]" />
			</span>
			<span class="min-w-0 flex-1">
				<span class="block text-sm font-bold tracking-[-0.01em]">Add another website</span>
				<span class="mt-0.5 block text-xs leading-relaxed text-muted-foreground">Each site has its own plan, services and publishing setup.</span>
			</span>
			<ArrowRight class="hidden size-4 flex-none text-muted-foreground/60 transition-transform duration-150 group-hover:translate-x-0.5 group-hover:text-primary sm:block" aria-hidden="true" />
		</button>
	</div>
{:else}
	<section class="surface relative overflow-hidden p-8 sm:p-12">
		<div class="pointer-events-none absolute inset-0 paper-glow opacity-70" aria-hidden="true"></div>
		<div class="relative flex max-w-lg flex-col items-start">
			<span class="grid size-12 place-items-center rounded-2xl border border-border bg-card text-primary shadow-[var(--shadow-card)]" aria-hidden="true">
				<FolderOpen class="size-6" strokeWidth={1.6} />
			</span>
			<h2 class="mt-5 text-2xl font-extrabold tracking-[-0.03em]">Your first website starts here</h2>
			<p class="mt-2 text-sm leading-relaxed text-muted-foreground">
				Add its name, connect your services, and start building a content plan.
			</p>
			<Button size="sm" class="mt-5" onclick={openCreate}>
				<Plus class="size-3.5" />
				Add website
			</Button>
		</div>
	</section>
{/if}

<Modal bind:open={modalOpen} title="Add a website" description="Connect WordPress and your writing services after this step.">
	<form onsubmit={createProject} class="flex flex-col gap-4">
		<div class="flex flex-col gap-1.5">
			<Label for="project-name">Website name <span class="text-destructive">*</span></Label>
			<Input id="project-name" bind:value={form.name} placeholder="Your business name" required autocomplete="off" />
		</div>

		<Collapsible.Root bind:open={advancedOpen} class="rounded-xl border border-border bg-muted/40">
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
			<p class="rounded-[10px] border border-destructive/25 bg-destructive/5 px-3 py-2 text-sm text-destructive" role="alert">{formError}</p>
		{/if}

		<div class="flex justify-end gap-2 pt-1">
			<Button type="button" variant="ghost" onclick={() => (modalOpen = false)}>Cancel</Button>
			<Button type="submit" disabled={saving}>{saving ? "Adding…" : "Add website"}</Button>
		</div>
	</form>
</Modal>
