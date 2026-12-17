<script lang="ts">
	import { Download, ExternalLink, Copy, Check, ShieldCheck, KeyRound } from "@lucide/svelte";
	import { Button } from "$lib/components/ui/button";
	import { Input } from "$lib/components/ui/input";
	import { Textarea } from "$lib/components/ui/textarea";
	import { Checkbox } from "$lib/components/ui/checkbox";
	import { Badge } from "$lib/components/ui/badge";
	import StatusBadge from "$lib/components/app/StatusBadge.svelte";
	import { act, isErrorEnvelope } from "$lib/api";
	import { confirmDialog } from "$lib/confirm.svelte";
	import { toast } from "svelte-sonner";
	import { listOf, toInt, locDt } from "$lib/format";

	let { ctx, projectId }: { ctx: Record<string, any>; projectId: string } = $props();

	let cfg = $derived<Record<string, any>>(ctx.index_now ?? {});
	let ready = $derived(!!ctx.index_now_ready);
	let key = $derived(String(ctx.index_now_key || ""));
	let keyUrl = $derived(String(ctx.index_now_key_url || ""));
	let rootUrl = $derived(String(ctx.index_now_root_url || ""));
	let published = $derived(listOf<Record<string, any>>(ctx.index_now_published));
	let publishedTotal = $derived(toInt(ctx.index_now_published_total));
	let jobs = $derived(listOf<Record<string, any>>(ctx.index_now_jobs));

	let host = $state("");
	let endpoint = $state("");
	let keyLocation = $state("");
	let gscProperty = $state("");
	let autoPublish = $state(true);
	let autoUpdate = $state(true);
	let urls = $state("");
	let busy = $state(false);
	let copied = $state("");

	$effect(() => {
		host = String(cfg.host || ctx.index_now_default_host || "");
		endpoint = String(cfg.endpoint || ctx.index_now_default_endpoint || "");
		keyLocation = String(cfg.key_location || "");
		gscProperty = String(cfg.gsc_property || "");
		autoPublish = cfg.auto_publish !== false;
		autoUpdate = cfg.auto_update !== false;
	});

	async function saveConfig(e: SubmitEvent) {
		e.preventDefault();
		busy = true;
		await act(`/projects/${projectId}/index-now/config`, {
			host,
			endpoint,
			key_location: keyLocation,
			gsc_property: gscProperty,
			auto_publish: autoPublish,
			auto_update: autoUpdate,
		});
		busy = false;
	}

	async function verify() {
		busy = true;
		await act(`/projects/${projectId}/index-now/verify`, {});
		busy = false;
	}

	async function regenerate() {
		const ok = await confirmDialog({ title: "Generate a new key?", description: "The file on your site stops matching until you replace it.", confirmLabel: "New key", destructive: true });
		if (!ok) return;
		await act(`/projects/${projectId}/index-now/key`, {});
	}

	async function submitUrls(e: SubmitEvent) {
		e.preventDefault();
		if (!urls.trim()) return;
		busy = true;
		const env = await act(`/projects/${projectId}/index-now/submit`, { urls });
		busy = false;
		if (!isErrorEnvelope(env)) urls = "";
	}

	async function submitOne(url: string) {
		await act(`/projects/${projectId}/index-now/submit`, { urls: url });
	}

	async function submitAll() {
		await act(`/projects/${projectId}/index-now/submit-all`, {});
	}

	async function copyText(text: string, tag: string) {
		try {
			await navigator.clipboard.writeText(text);
			copied = tag;
			toast.success("Copied");
			setTimeout(() => (copied = ""), 1500);
		} catch {
			toast.error("Could not copy");
		}
	}
</script>

<div class="mb-4">
	<h2 class="text-xl font-bold tracking-[-0.02em]">Index Now</h2>
	<p class="mt-1 max-w-2xl text-sm leading-relaxed text-muted-foreground">Tell the search engines a page is live — and see what each engine actually receives.</p>
</div>

<section class="mb-4 overflow-hidden rounded-xl border border-border bg-card">
	<div class="flex flex-col gap-3 p-5">
		<div class="flex flex-wrap items-center gap-2">
			<Badge variant="secondary" class="bg-success/12 text-success">Bing · Yandex · Naver · Seznam · Yep</Badge>
			<Badge variant="secondary" class="bg-warning/15 text-warning">Google: not on IndexNow</Badge>
		</div>
		<p class="max-w-2xl text-sm leading-relaxed text-muted-foreground">
			One IndexNow submission is shared with every participating engine, so there is nothing to configure per engine. Google has never joined IndexNow — for Google, use the “Request indexing” link next to each URL below, which opens Google’s own URL Inspection tool.
		</p>
		<p class="max-w-2xl text-xs leading-relaxed text-muted-foreground/80">A submission is a receipt, not a promise: the engines decide when (and whether) to crawl.</p>
	</div>
</section>

<section class="mb-4 overflow-hidden rounded-xl border border-border bg-card">
	<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
		<h3 class="mono-label text-muted-foreground">Setup</h3>
		{#if ready && cfg.healthStatus}<StatusBadge status={cfg.healthStatus} label={String(cfg.healthStatus)} />{/if}
	</div>
	<form onsubmit={saveConfig} class="flex flex-col gap-4 p-5">
		<div class="grid grid-cols-1 gap-4 sm:grid-cols-2">
			<label class="flex min-w-0 flex-col gap-1.5">
				<span class="text-[0.8125rem] font-medium text-foreground/85">Website host</span>
				<Input bind:value={host} dir="ltr" autocomplete="off" placeholder="example.com" />
				<span class="text-xs leading-relaxed text-muted-foreground">The domain whose pages you submit. Must match the URLs exactly, without a path.</span>
				{#if ctx.index_now_site_url}
					<span class="text-xs leading-relaxed text-muted-foreground">Publishing to <span class="font-mono" dir="ltr">{ctx.index_now_site_url}</span>. IndexNow takes the domain only — page paths (like a /blog install) are fine, every submitted URL just has to be on this domain.</span>
				{/if}
			</label>
			<label class="flex min-w-0 flex-col gap-1.5">
				<span class="text-[0.8125rem] font-medium text-foreground/85">IndexNow endpoint</span>
				<Input bind:value={endpoint} dir="ltr" autocomplete="off" placeholder={ctx.index_now_default_endpoint || "https://api.indexnow.org/indexnow"} />
				<span class="text-xs leading-relaxed text-muted-foreground">One participating endpoint is enough — the submission is shared with the others.</span>
			</label>
		</div>
		<div class="grid grid-cols-1 gap-4 sm:grid-cols-2">
			<label class="flex min-w-0 flex-col gap-1.5">
				<span class="text-[0.8125rem] font-medium text-foreground/85">Key file URL (optional)</span>
				<Input bind:value={keyLocation} dir="ltr" autocomplete="off" placeholder={`https://${cfg.host || "example.com"}/${key || "<key>"}.txt`} />
				<span class="text-xs leading-relaxed text-muted-foreground">Only when the file is not at the domain root. Leave empty when the file is at <span class="font-mono" dir="ltr">{rootUrl || "https://<host>/<key>.txt"}</span></span>
			</label>
			<label class="flex min-w-0 flex-col gap-1.5">
				<span class="text-[0.8125rem] font-medium text-foreground/85">Search Console property (for the Google links)</span>
				<Input bind:value={gscProperty} dir="ltr" autocomplete="off" placeholder={ctx.index_now_gsc_property || "sc-domain:example.com"} />
				<span class="text-xs leading-relaxed text-muted-foreground">Empty means the Domain property of the website host. A URL-prefix property must include the trailing slash.</span>
				{#if gscProperty.startsWith("http")}
					<span class="text-xs leading-relaxed text-warning">That is a URL-prefix property. Clear this field and save to go back to <span class="font-mono" dir="ltr">sc-domain:{cfg.host}</span>.</span>
				{/if}
			</label>
		</div>
		<div class="flex flex-col gap-2.5">
			<label class="flex cursor-pointer items-start gap-3">
				<Checkbox bind:checked={autoPublish} />
				<span class="text-sm leading-snug">Submit automatically after a new article is published</span>
			</label>
			<label class="flex cursor-pointer items-start gap-3">
				<Checkbox bind:checked={autoUpdate} />
				<span class="text-sm leading-snug">Submit automatically after a content update</span>
			</label>
		</div>
		<div class="flex flex-wrap items-center gap-2 border-t border-border pt-4">
			<Button type="submit" size="sm" disabled={busy}>{busy ? "Saving…" : "Save"}</Button>
		</div>
	</form>
</section>

<section class="mb-4 overflow-hidden rounded-xl border border-border bg-card">
	<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
		<h3 class="mono-label text-muted-foreground">Key file</h3>
		{#if keyUrl}<span class="truncate text-xs text-muted-foreground" dir="ltr">{keyUrl}</span>{/if}
	</div>
	<div class="flex flex-col gap-3 p-5">
		{#if ctx.index_now_mismatch}
			<div class="flex items-start gap-2.5 rounded-[10px] border border-destructive/30 bg-destructive/5 p-3">
				<span class="mt-0.5 text-sm font-bold text-destructive" aria-hidden="true">!</span>
				<div class="min-w-0">
					<p class="text-sm font-medium">The key file URL and the website host disagree</p>
					<p class="mt-1 text-xs leading-relaxed text-muted-foreground">The file URL is on <span class="font-mono" dir="ltr">{ctx.index_now_key_host}</span> but the website host is <span class="font-mono" dir="ltr">{cfg.host}</span>. IndexNow verifies the key on the host you submit and then requires every URL to belong to it, so submissions are rejected until both match.</p>
				</div>
			</div>
		{/if}

		{#if key}
			<p class="text-sm leading-relaxed text-foreground/80">Put this file on your site yourself — EzDistro does not write to it. The file name is the key and the content is the key, nothing else.</p>
			<ol class="ms-4 list-decimal space-y-1.5 text-sm leading-relaxed text-muted-foreground">
				<li>Download the file and upload it to the domain root, so it opens at <span class="font-mono text-xs" dir="ltr">{rootUrl || "https://<host>/<key>.txt"}</span>.</li>
				<li>If the site lives in a subfolder (e.g. /blog) and you cannot write to the domain root, put the file anywhere on the same host and paste its full URL into “Key file URL” above.</li>
				<li>It must be served directly: no redirect, no login, no CDN rule, and nothing else in the response body.</li>
				<li>Press “Verify key file”. It checks the URL above and tells you exactly what an engine would get.</li>
			</ol>
			<div class="flex flex-wrap items-center gap-2">
				<code class="rounded-[10px] border border-border bg-muted px-3 py-1.5 font-mono text-xs" dir="ltr">{key}</code>
				<a class="inline-flex h-7 items-center gap-1 rounded-lg px-2 text-xs font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-foreground" href={`/projects/${projectId}/index-now/key.txt`} download={`${key}.txt`}>
					<Download class="size-3.5" /> Download
				</a>
				{#if keyUrl}
					<a class="inline-flex h-7 items-center gap-1 rounded-lg px-2 text-xs font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-foreground" href={keyUrl} target="_blank" rel="noopener">
						<ExternalLink class="size-3.5" /> Open file
					</a>
				{/if}
				<Button size="xs" onclick={verify} disabled={busy}><ShieldCheck class="size-3.5" /> Verify key file</Button>
				<Button variant="ghost" size="xs" class="text-warning" onclick={regenerate}><KeyRound class="size-3.5" /> New key</Button>
			</div>
		{:else}
			<div class="flex items-start gap-2.5 rounded-[10px] border border-border bg-muted/40 p-3">
				<span class="mt-0.5 text-muted-foreground" aria-hidden="true">→</span>
				<div class="min-w-0">
					<p class="text-sm font-medium">No key yet</p>
					<p class="mt-1 text-xs leading-relaxed text-muted-foreground">Press Save above. EzDistro generates the key and shows the exact URL the file has to exist at.</p>
				</div>
			</div>
		{/if}
	</div>
</section>

<section class="mb-4 overflow-hidden rounded-xl border border-border bg-card">
	<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
		<h3 class="mono-label text-muted-foreground">Submit URLs</h3>
		<span class="text-xs text-muted-foreground">one per line</span>
	</div>
	<form onsubmit={submitUrls} class="flex flex-col gap-3 p-5">
		<Textarea bind:value={urls} rows={5} dir="ltr" class="font-mono text-xs leading-relaxed" placeholder={`https://${cfg.host || "example.com"}/blog/my-new-article`} aria-label="URLs to submit" />
		<div class="flex flex-wrap items-center gap-2">
			<Button type="submit" size="sm" disabled={busy || !ready}>Submit to IndexNow</Button>
			{#if !ready}<span class="text-xs text-muted-foreground">Save the host and key first.</span>{/if}
		</div>
	</form>
</section>

{#if published.length}
<section class="mb-4 overflow-hidden rounded-xl border border-border bg-card">
	<div class="flex flex-wrap items-center justify-between gap-2 border-b border-border px-5 py-3.5">
		<div class="flex min-w-0 items-center gap-2">
			<h3 class="mono-label text-muted-foreground">Published articles</h3>
			<span class="text-xs text-muted-foreground">{published.length} newest of {publishedTotal}</span>
		</div>
		<div class="flex flex-wrap items-center gap-2">
			{#if ctx.index_now_gsc_home}
				<a class="inline-flex h-7 items-center gap-1 rounded-lg px-2 text-xs font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-foreground" href={ctx.index_now_gsc_home} target="_blank" rel="noopener">Search Console</a>
			{/if}
			<Button size="xs" onclick={submitAll} disabled={busy || !ready}>Submit all {publishedTotal}</Button>
		</div>
	</div>
	<div class="overflow-x-auto">
		<table class="w-full text-sm">
			<thead>
				<tr class="border-b border-border text-[0.7rem] uppercase tracking-[0.073em] text-muted-foreground">
					<th class="px-4 py-2.5 text-start font-normal">Article</th>
					<th class="px-4 py-2.5 text-end font-normal">Engines</th>
				</tr>
			</thead>
			<tbody class="divide-y divide-border">
				{#each published as row (row.url)}
					<tr class="transition-colors hover:bg-muted/35">
						<td class="max-w-80 px-4 py-3">
							<a href={row.url} target="_blank" rel="noopener" class="block truncate text-xs font-medium hover:text-primary" title={row.url}>{row.title}</a>
						</td>
						<td class="whitespace-nowrap px-4 py-3 text-end">
							<div class="flex items-center justify-end gap-1">
								<Button variant="ghost" size="xs" onclick={() => submitOne(row.url)} disabled={busy || !ready}>IndexNow</Button>
								<button type="button" class="grid size-7 place-items-center rounded-lg text-muted-foreground hover:bg-muted hover:text-foreground" onclick={() => copyText(row.url, row.url)} title="Copy this page URL" aria-label="Copy the page URL">
									{#if copied === row.url}<Check class="size-3.5 text-success" />{:else}<Copy class="size-3.5" />{/if}
								</button>
							</div>
						</td>
					</tr>
				{/each}
			</tbody>
		</table>
	</div>
</section>
{/if}

<section class="overflow-hidden rounded-xl border border-border bg-card">
	<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
		<h3 class="mono-label text-muted-foreground">Submissions</h3>
		<a href="/jobs?job_type=notify_search_engines" class="text-xs font-medium text-primary hover:underline">Open in Activity</a>
	</div>
	{#if jobs.length}
		<div class="overflow-x-auto">
			<table class="w-full text-sm">
				<thead>
					<tr class="border-b border-border text-[0.7rem] uppercase tracking-[0.073em] text-muted-foreground">
						<th class="px-4 py-2.5 text-start font-normal">Status</th>
						<th class="px-3 py-2.5 text-start font-normal">Source</th>
						<th class="px-3 py-2.5 text-start font-normal">URLs</th>
						<th class="px-3 py-2.5 text-start font-normal">Engine reply</th>
						<th class="px-4 py-2.5 text-start font-normal">Time</th>
					</tr>
				</thead>
				<tbody class="divide-y divide-border">
					{#each jobs as j (j.id)}
						<tr>
							<td class="px-4 py-3"><StatusBadge status={j.status} /></td>
							<td class="px-3 py-3 text-xs text-muted-foreground">{j.payload?.source || "—"}</td>
							<td class="px-3 py-3 text-xs tabular-nums">{toInt(listOf(j.payload?.urls).length)}</td>
							<td class="max-w-64 px-3 py-3 text-xs text-muted-foreground">
								{#if j.errorMessage}<span class="text-destructive">{String(j.errorMessage).slice(0, 120)}</span>
								{:else if j.result?.statusCode}<span dir="ltr">HTTP {j.result.statusCode} · {j.result.host || ""}</span>
								{:else}—{/if}
							</td>
							<td class="whitespace-nowrap px-4 py-3 text-xs text-muted-foreground">{locDt(j.created)}</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	{:else}
		<div class="p-5 text-sm text-muted-foreground">Nothing submitted yet. Publish an article, or paste URLs above — every submission shows up here with the engine’s reply.</div>
	{/if}
</section>
