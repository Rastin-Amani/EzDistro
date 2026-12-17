<script lang="ts">
	import { Button } from "$lib/components/ui/button";
</script>

<div class="flex flex-col items-start gap-3 py-16">
	<p class="mono-label text-muted-foreground">Not found</p>
	<h1 class="text-2xl font-bold tracking-[-0.02em]">This page could not be found</h1>
	<p class="max-w-md text-sm leading-relaxed text-muted-foreground">
		The page may have been moved or deleted. Head back to your dashboard to continue.
	</p>
	<Button href="/dashboard" class="mt-2">Back to overview</Button>
</div>
