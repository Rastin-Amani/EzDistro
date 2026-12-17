<script lang="ts">
	import { onDestroy } from "svelte";
	import { Button } from "$lib/components/ui/button";
	import StatusBadge from "$lib/components/app/StatusBadge.svelte";
	import Empty from "$lib/components/app/Empty.svelte";
	import { act, getPartial, isErrorEnvelope } from "$lib/api";
	import { confirmDialog } from "$lib/confirm.svelte";
	import { emitRefresh } from "$lib/store.svelte";
	import { listOf, toInt } from "$lib/format";

	let { ctx, projectId }: { ctx: Record<string, any>; projectId: string } = $props();
	let jobs = $state<Record<string, any>[]>([]);

	$effect(() => {
		jobs = listOf<Record<string, any>>(ctx.jobs);
	});

	async function poll() {
		const env = await getPartial(`/projects/${projectId}/tabs/jobs`, true);
		if (env.kind === "template" && Array.isArray(env.context?.jobs)) jobs = env.context.jobs;
	}

	const timer = setInterval(poll, 5000);
	onDestroy(() => clearInterval(timer));

	async function cancelJob(j: Record<string, any>) {
		const ok = await confirmDialog({ title: "Cancel this job?", description: "The job stops at the first opportunity.", confirmLabel: "Cancel job", destructive: true });
		if (!ok) return;
		await act(`/jobs/${j.id}/cancel`, {});
		void poll();
	}
	async function retryJob(j: Record<string, any>) {
		await act(`/jobs/${j.id}/retry`, {});
		void poll();
	}
</script>

<div class="mb-4">
	<h2 class="text-xl font-bold tracking-[-0.02em]">Jobs</h2>
	<p class="mt-1 max-w-2xl text-sm leading-relaxed text-muted-foreground">Running jobs and history.</p>
</div>

{#if jobs.length}
	<section class="overflow-hidden rounded-xl border border-border bg-card">
		<div class="flex items-center justify-between gap-2 border-b border-border px-5 py-3.5">
			<h3 class="mono-label text-muted-foreground">Jobs</h3>
			<span class="text-xs tabular-nums text-muted-foreground">{jobs.length}</span>
		</div>
		<div class="overflow-x-auto">
			<table class="w-full text-sm">
				<thead>
					<tr class="border-b border-border text-[0.7rem] uppercase tracking-[0.073em] text-muted-foreground">
						<th class="px-4 py-2.5 text-start font-normal">Type</th>
						<th class="px-3 py-2.5 text-start font-normal">Status</th>
						<th class="px-3 py-2.5 text-start font-normal">Progress</th>
						<th class="px-3 py-2.5 text-start font-normal">Message</th>
						<th class="px-3 py-2.5 text-start font-normal">Attempt</th>
						<th class="px-4 py-2.5 text-end font-normal"><span class="sr-only">Actions</span></th>
					</tr>
				</thead>
				<tbody class="divide-y divide-border">
					{#each jobs as j (j.id)}
						<tr class="transition-colors hover:bg-muted/35">
							<td class="whitespace-nowrap px-4 py-3 text-xs">
								<a href={`/jobs/${j.id}`} class="font-medium hover:text-primary">{j.type}</a>
							</td>
							<td class="px-3 py-3"><StatusBadge status={j.status} /></td>
							<td class="w-32 px-3 py-3">
								<div class="flex items-center gap-2">
									<div class="h-1.5 w-16 overflow-hidden rounded-full bg-muted">
										<div class="h-full rounded-full bg-primary transition-[width]" style={`width: ${Math.min(100, toInt(j.progress))}%`}></div>
									</div>
									<span class="text-xs tabular-nums">{toInt(j.progress)}%</span>
								</div>
							</td>
							<td class="max-w-52 px-3 py-3 text-xs">
								<p class="truncate">{j.progressMessage || "—"}</p>
								{#if j.stage}<p class="truncate text-muted-foreground" dir="ltr">{j.stage}</p>{/if}
								{#if j.currentItem && j.totalItems}<p class="text-muted-foreground">{j.currentItem} / {j.totalItems}</p>{/if}
							</td>
							<td class="px-3 py-3 text-xs tabular-nums">{toInt(j.attempts)}/{toInt(j.maxAttempts) || 3}</td>
							<td class="whitespace-nowrap px-4 py-3 text-end">
								{#if ["pending", "retrying", "running"].includes(j.status)}
									<Button variant="ghost" size="xs" class="text-warning" onclick={() => cancelJob(j)}>Cancel</Button>
								{:else if j.status === "failed"}
									<Button variant="ghost" size="xs" class="text-primary" onclick={() => retryJob(j)}>Retry</Button>
								{/if}
							</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	</section>
{:else}
	<Empty title="No jobs" hint="Jobs for this website will appear here." compact />
{/if}
