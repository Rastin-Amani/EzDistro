<script lang="ts">
	let {
		loader,
		props = {},
	}: {
		loader: () => Promise<any>;
		props?: Record<string, any>;
	} = $props();

	let Component = $state<any>(null);
	let failed = $state(false);

	$effect(() => {
		const load = loader;
		let active = true;
		Component = null;
		failed = false;
		load()
			.then((mod) => {
				if (active) Component = mod.default;
			})
			.catch(() => {
				if (active) failed = true;
			});
		return () => {
			active = false;
		};
	});
</script>

{#if Component}
	<Component {...props} />
{:else if failed}
	<div class="surface border-destructive/25 bg-destructive/5 p-5 text-sm" role="alert">
		<p class="font-semibold">Could not load this page. Check your connection and reload.</p>
	</div>
{:else}
	<div class="animate-pulse-soft space-y-4" aria-busy="true" aria-live="polite">
		<div class="h-16 rounded-xl border border-border bg-card"></div>
		<div class="h-9 w-2/3 rounded-lg border border-border bg-card"></div>
		<div class="h-72 rounded-xl border border-border bg-card"></div>
	</div>
{/if}
