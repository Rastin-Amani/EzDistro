<script lang="ts">
	import { onDestroy } from "svelte";
	import { Button } from "$lib/components/ui/button";
	import { Badge } from "$lib/components/ui/badge";
	import PageHeader from "$lib/components/app/PageHeader.svelte";
	import { getPage } from "$lib/api";
	import { router } from "$lib/router.svelte";
	import { onRefresh, setShellContext, startLoading, stopLoading } from "$lib/store.svelte";
	import { toInt, statusLabel } from "$lib/format";

	let ctx = $state<Record<string, any> | null>(null);
	let loadError = $state("");
	let seq = 0;

	async function load(showSpinner = true) {
		const mySeq = ++seq;
		if (showSpinner) startLoading();
		try {
			const env = await getPage("/billing/checkout/return" + router.search);
			if (mySeq !== seq) return;
			if (env.kind === "template") {
				ctx = env.context ?? {};
				setShellContext(ctx);
				loadError = "";
			} else if (env.kind === "error") {
				loadError = env.message || "Could not confirm your payment.";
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

	let invoice = $derived<Record<string, any> | null>(ctx?.invoice ?? null);
</script>

<PageHeader title="Payment status" subtitle="We confirm every payment with the provider before activating a plan." eyebrow="Billing">
	<Button variant="ghost" size="sm" href="/billing">Back to billing</Button>
</PageHeader>

{#if loadError && !ctx}
	<div class="rounded-xl border border-destructive/25 bg-destructive/5 p-5 text-sm">
		<p class="font-semibold">{loadError}</p>
		<Button variant="outline" size="sm" class="mt-3" onclick={() => void load()}>Try again</Button>
	</div>
{:else if !ctx}
	<div class="animate-pulse-soft h-36 rounded-xl border border-border bg-card" aria-busy="true"></div>
{:else}
	<section class="surface p-5">
		{#if !invoice}
			<div class="flex items-start gap-3">
				<Badge variant="secondary" class="mt-0.5 bg-secondary text-secondary-foreground">Unknown</Badge>
				<div class="text-sm">
					<p class="font-semibold">We could not find that payment</p>
					<p class="mt-1 leading-relaxed text-muted-foreground">
						If you just paid, your plan will appear on the billing page as soon as we verify the sale with Gumroad.
					</p>
				</div>
			</div>
		{:else if invoice.status === "paid"}
			<div class="flex items-start gap-3">
				<Badge variant="secondary" class="mt-0.5 bg-success/12 text-success">Paid</Badge>
				<div class="text-sm">
					<p class="font-semibold">Payment confirmed</p>
					<p class="mt-1 leading-relaxed text-muted-foreground">
						{#if toInt(invoice.planDays)}Your plan is active for {toInt(invoice.planDays)} days.{/if}
						{#if toInt(invoice.credits)}{toInt(invoice.credits)} managed-AI credits were added to your account.{/if}
						{#if !toInt(invoice.planDays) && !toInt(invoice.credits)}We received your payment.{/if}
					</p>
					<div class="mt-3 flex flex-wrap gap-2">
						<Button size="sm" href="/billing">View plan</Button>
						<Button variant="ghost" size="sm" href="/projects">Back to projects</Button>
					</div>
				</div>
			</div>
		{:else}
			<div class="flex items-start gap-3">
				<Badge variant="secondary" class="mt-0.5 bg-warning/15 text-warning">
					{statusLabel(String(invoice.status || "pending"))}
				</Badge>
				<div class="text-sm">
					<p class="font-semibold">Waiting for confirmation</p>
					<p class="mt-1 leading-relaxed text-muted-foreground">
						Your payment has not been confirmed yet. Gumroad can take a moment to report a sale; you can close this page — your plan is activated automatically once we verify it.
					</p>
					<div class="mt-3 flex flex-wrap gap-2">
						<Button variant="ghost" size="sm" href={`/billing/invoices/${invoice.id}`}>View invoice</Button>
						<Button variant="ghost" size="sm" href="/billing">Back to billing</Button>
					</div>
				</div>
			</div>
		{/if}
	</section>
{/if}
