<script lang="ts">
	import { getPage } from "$lib/api";

	let { target }: { target: string } = $props();

	$effect(() => {
		void getPage("/");
	});
</script>

<div class="grid min-h-dvh place-items-center bg-background text-sm text-muted-foreground">
	Opening {target}…
</div>
