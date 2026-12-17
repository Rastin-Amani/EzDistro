<script lang="ts">
	import * as Select from "$lib/components/ui/select";
	import type { Option } from "$lib/format";

	let {
		value = $bindable(""),
		options = [],
		placeholder = "Select…",
		id = undefined,
		disabled = false,
		class: className = "",
		onchange = undefined,
	}: {
		value?: string;
		options: Option[];
		placeholder?: string;
		id?: string;
		disabled?: boolean;
		class?: string;
		onchange?: (value: string) => void;
	} = $props();

	const NONE = "__ez_none__";

	let internal = $derived(value === "" ? NONE : String(value));
	let mapped = $derived(
		options.map((o) => ({ value: o.value === "" ? NONE : o.value, label: o.label })),
	);
	let selectedLabel = $derived(
		mapped.find((o) => o.value === internal)?.label ?? (value === "" ? placeholder : String(value)),
	);

	function onSelect(next: unknown) {
		const raw = next == null ? "" : String(next);
		const mappedValue = raw === NONE ? "" : raw;
		value = mappedValue;
		onchange?.(mappedValue);
	}
</script>

<Select.Root
	type="single"
	value={internal}
	onValueChange={onSelect}
	{disabled}
>
	<Select.Trigger id={id} class={`w-full ${className}`}>
		<span class={value === "" ? "truncate text-muted-foreground" : "truncate"}>{selectedLabel}</span>
	</Select.Trigger>
	<Select.Content>
		{#if placeholder && !mapped.some((o) => o.value === internal)}
			<Select.Item value={NONE} label={placeholder}>{placeholder}</Select.Item>
		{/if}
		{#each mapped as option (option.value)}
			<Select.Item value={option.value} label={option.label}>{option.label}</Select.Item>
		{/each}
	</Select.Content>
</Select.Root>
