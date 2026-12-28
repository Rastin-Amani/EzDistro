<script lang="ts">
	import { Badge } from "$lib/components/ui/badge";
	import { statusLabel, statusTone, type StatusTone } from "$lib/format";

	let {
		status,
		label = undefined,
		tone = undefined,
		class: className = "",
	}: { status: string | null | undefined; label?: string; tone?: StatusTone; class?: string } = $props();

	/* Color lives in the dot; the label stays ink so every status clears AA. */
	const dotClass: Record<StatusTone, string> = {
		neutral: "bg-muted-foreground/60",
		info: "bg-info",
		success: "bg-success",
		warning: "bg-warning",
		error: "bg-destructive",
	};
	let resolvedTone = $derived(tone ?? statusTone(status));
</script>

<Badge variant="secondary" class={`border-border bg-secondary text-secondary-foreground ${className}`}>
	<span class={`size-1.5 flex-none rounded-full ${dotClass[resolvedTone]}`} aria-hidden="true"></span>
	{label ?? statusLabel(status)}
</Badge>
